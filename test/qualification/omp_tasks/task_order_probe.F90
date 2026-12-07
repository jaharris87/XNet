!***************************************************************************************************
! Ordering probe for the OpenMP target tasks used by cross_sect (issue 65).
!
! A producer target loop is delayed by a fixed amount of arithmetic and then copies a host-written,
! generation-tagged input into a work array. A consumer target loop copies the work array into a
! separate output array. The host reads the output immediately after the join and then overwrites
! the input for the next generation. By default the two loops use the same macros, clauses and
! taskgroup as cross_sect. Preprocessor variants:
!   PROBE_SYNC           no nowait, depend or taskgroup (the previous synchronous spelling);
!   PROBE_SYNC_CONSUMER  consumer keeps depend(in) but not nowait, and there is no taskgroup;
!   PROBE_NO_DEPEND      consumer loses its depend clause (negative control);
!   PROBE_NO_JOIN        no taskgroup (negative control for the nowait consumer);
!   PROBE_SPLIT_TARGET   each loop is a standalone target construct around teams distribute. This
!                        is not the production spelling; it checks the probe on a compiler that
!                        loses dependence clauses on combined target constructs.
!
! Usage: task_order_probe {team|direct} [delay_iterations [generations]]
!   team   runs the generations inside a host parallel region (one thread creates the tasks), so a
!          host-fallback runtime can execute deferred target tasks on other threads;
!   direct creates the tasks outside any host parallel region, as XNet does in GPU builds.
!***************************************************************************************************
#include "xnet_macros.fh"

#if !defined(XNET_OMP_OL)
#error "task_order_probe requires OpenMP target offload macros"
#endif

! Producer and consumer clauses and whether a taskgroup joins them.
#if defined(PROBE_SYNC)
#define PROBE_OUT
#define PROBE_IN
#elif defined(PROBE_SYNC_CONSUMER) && defined(PROBE_NO_DEPEND)
#define PROBE_OUT          XNOWAIT_OUT(probe_dep)
#define PROBE_IN
#elif defined(PROBE_SYNC_CONSUMER)
#define PROBE_OUT          XNOWAIT_OUT(probe_dep)
#define PROBE_IN           depend(in:probe_dep)
#elif defined(PROBE_NO_DEPEND)
#define PROBE_OUT          XNOWAIT_OUT(probe_dep)
#define PROBE_IN           nowait
#else
#define PROBE_OUT          XNOWAIT_OUT(probe_dep)
#define PROBE_IN           XNOWAIT_IN(probe_dep)
#endif
#if !defined(PROBE_SYNC) && !defined(PROBE_SYNC_CONSUMER) && !defined(PROBE_NO_JOIN)
#define PROBE_GROUP
#endif

Module task_order_probe_kernels
  Implicit None
  Integer, Parameter :: dp = Kind(1.0d0)
  Integer, Parameter :: n = 4096

Contains

  Subroutine run_generations(ngen, delay, input, work, output, sink, stale_generations, bad_elements, &
      & first_stale, enqueue_time, join_time)
    Use omp_lib, Only: omp_get_wtime
    Integer, Intent(in) :: ngen, delay
    Real(dp), Intent(inout) :: input(n), work(n), output(n), sink(n)
    Integer, Intent(out) :: stale_generations, bad_elements, first_stale
    Real(dp), Intent(out) :: enqueue_time, join_time

    Integer :: g, i, k, nbad
    Real(dp) :: x, t0, t1, t2
    Integer :: probe_dep ! Dependence locator only; never read or written

    stale_generations = 0
    bad_elements = 0
    first_stale = 0
    enqueue_time = 0.0_dp
    join_time = 0.0_dp

    Do g = 1, ngen

      ! The host writes the next generation into mapped input, reusing the previous workspace.
      input = Real(g,dp)
      !XDIR XUPDATE &
      !XDIR XDEVICE(input)

      t0 = omp_get_wtime()
#if defined(PROBE_GROUP)
      !XTASKDIR taskgroup
#endif

      ! Producer: fixed arithmetic delay, then publish the generation in work.
#if defined(PROBE_SPLIT_TARGET)
      !$omp target PROBE_OUT
      !$omp teams distribute private(x)
#else
      !XDIR XLOOP_OUTER(1) PROBE_OUT &
      !XDIR XPRIVATE(x) &
      !XDIR XPRESENT(input,work,sink)
#endif
      Do i = 1, n
        x = 1.0_dp + Real(i,dp)*1.0e-6_dp
        Do k = 1, delay
          x = sqrt(x + 1.0_dp)
        EndDo
        sink(i) = x
        work(i) = input(i)
      EndDo
#if defined(PROBE_SPLIT_TARGET)
      !$omp end teams distribute
      !$omp end target
#endif

      ! Consumer: copy work into a distinct output array.
#if defined(PROBE_SPLIT_TARGET)
      !$omp target PROBE_IN
      !$omp teams distribute
#else
      !XDIR XLOOP_OUTER(1) PROBE_IN &
      !XDIR XPRESENT(work,output)
#endif
      Do i = 1, n
        output(i) = work(i)
      EndDo
#if defined(PROBE_SPLIT_TARGET)
      !$omp end teams distribute
      !$omp end target
#endif

      t1 = omp_get_wtime()
#if defined(PROBE_GROUP)
      !XTASKDIR end taskgroup
#endif
      t2 = omp_get_wtime()

      ! Read the result immediately after the join.
      !XDIR XUPDATE &
      !XDIR XHOST(output)
      nbad = Count(output /= Real(g,dp))
      If ( nbad > 0 ) Then
        stale_generations = stale_generations + 1
        bad_elements = bad_elements + nbad
        If ( first_stale == 0 ) first_stale = g
      EndIf
      enqueue_time = enqueue_time + (t1 - t0)
      join_time = join_time + (t2 - t0)
    EndDo

    ! Finish any outstanding tasks of the no-join control before the arrays are released.
    !XTASKDIR taskwait

    Return
  End Subroutine run_generations

End Module task_order_probe_kernels

Program task_order_probe
  Use, Intrinsic :: iso_fortran_env, Only: output_unit
  Use omp_lib, Only: omp_get_max_threads, omp_get_num_devices, omp_get_default_device, &
    & omp_is_initial_device
  Use task_order_probe_kernels, Only: dp, n, run_generations
  Implicit None

#if defined(PROBE_SYNC)
  Character(*), Parameter :: form = 'sync'
#elif defined(PROBE_SYNC_CONSUMER)
  Character(*), Parameter :: form = 'sync_consumer'
#else
  Character(*), Parameter :: form = 'taskgroup'
#endif
#if defined(PROBE_SPLIT_TARGET)
  Character(*), Parameter :: spelling = 'split'
#else
  Character(*), Parameter :: spelling = 'combined'
#endif
#if defined(PROBE_NO_DEPEND)
  Character(*), Parameter :: control = 'no_depend'
#elif defined(PROBE_NO_JOIN)
  Character(*), Parameter :: control = 'no_join'
#else
  Character(*), Parameter :: control = 'none'
#endif
  Character(len=16) :: mode, argument
  Integer :: delay, ngen, stale_generations, bad_elements, first_stale, istat
  Real(dp) :: input(n), work(n), output(n), sink(n)
  Real(dp) :: enqueue_time, join_time
  Logical :: offloaded

  mode = 'direct'
  delay = 20000
  ngen = 20
  If ( command_argument_count() >= 1 ) Call get_command_argument(1, mode)
  If ( command_argument_count() >= 2 ) Then
    Call get_command_argument(2, argument)
    Read(argument,*,iostat=istat) delay
    If ( istat /= 0 ) Stop 2
  EndIf
  If ( command_argument_count() >= 3 ) Then
    Call get_command_argument(3, argument)
    Read(argument,*,iostat=istat) ngen
    If ( istat /= 0 ) Stop 2
  EndIf
  If ( mode /= 'team' .and. mode /= 'direct' ) Stop 2

  offloaded = .false.
  !$omp target map(from:offloaded)
  offloaded = .not. omp_is_initial_device()
  !$omp end target

  input = 0.0_dp
  work = 0.0_dp
  output = -1.0_dp
  sink = 0.0_dp
  !XDIR XENTER_DATA &
  !XDIR XCOPYIN(input,work,output,sink)

  If ( mode == 'team' ) Then
    !$omp parallel default(shared)
    !$omp single
    Call run_generations(ngen, delay, input, work, output, sink, stale_generations, bad_elements, &
      & first_stale, enqueue_time, join_time)
    !$omp end single
    !$omp end parallel
  Else
    Call run_generations(ngen, delay, input, work, output, sink, stale_generations, bad_elements, &
      & first_stale, enqueue_time, join_time)
  EndIf

  !XDIR XUPDATE &
  !XDIR XHOST(sink)
  !XDIR XEXIT_DATA &
  !XDIR XDELETE(input,work,output,sink)

  Write(output_unit,"(a,3(1x,a))") 'XNET_TASK_PROBE form_spelling_control', form, spelling, control
  Write(output_unit,"(a,1x,a)") 'XNET_TASK_PROBE mode', Trim(mode)
  Write(output_unit,"(a,1x,i0)") 'XNET_TASK_PROBE host_threads', omp_get_max_threads()
  Write(output_unit,"(a,1x,i0)") 'XNET_TASK_PROBE num_devices', omp_get_num_devices()
  Write(output_unit,"(a,1x,i0)") 'XNET_TASK_PROBE default_device', omp_get_default_device()
  Write(output_unit,"(a,1x,l1)") 'XNET_TASK_PROBE offloaded', offloaded
  Write(output_unit,"(a,2(1x,i0))") 'XNET_TASK_PROBE delay_generations', delay, ngen
  Write(output_unit,"(a,1x,es12.5)") 'XNET_TASK_PROBE sink_sum', Sum(sink)
  Write(output_unit,"(a,2(1x,es12.5))") 'XNET_TASK_PROBE enqueue_join_seconds', enqueue_time, join_time
  Write(output_unit,"(a,3(1x,i0))") 'XNET_TASK_PROBE stale_generations_elements_first', &
    & stale_generations, bad_elements, first_stale
  If ( stale_generations == 0 ) Then
    Write(output_unit,"(a)") 'XNET_TASK_PROBE ordered PASS'
  Else
    Write(output_unit,"(a)") 'XNET_TASK_PROBE ordered FAIL'
    Stop 1
  EndIf

End Program task_order_probe
