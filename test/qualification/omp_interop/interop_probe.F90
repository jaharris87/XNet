!***************************************************************************************************
! interop_probe.F90
! Probe for an OpenMP interop handoff around a HIP library call (issue 305).
!
! Each generation g runs an OpenMP producer that sets x = g after a fixed delay, a hipBLAS dgemm
! (library-side delay) and copy x -> y on a library stream of its own, and an OpenMP consumer that
! copies y -> z. The host then joins and counts elements of z that differ from g. The handoffs
! between the OpenMP queue and the library stream are what the forms vary; see README.md.
!
! Usage: interop_probe <form> <blocking|nonblocking> [delay [generations [dgemm_n]]]
!   forms: sync, bridge, bridge_no_in, bridge_no_out, bridge_per_call
! Exit status: 0 ordered, 1 stale, 2 bad arguments, 3 interop unavailable, 4 HIP/hipBLAS error.
!***************************************************************************************************

Module interop_probe_api
  Use, Intrinsic :: iso_c_binding, Only: c_int, c_double, c_ptr, c_intptr_t, c_null_ptr
  Implicit None
  Public

  ! The interop query routines are bound to the C runtime directly, as source/openmpf.F90 does,
  ! because not every tested omp_lib module provides them. Values are from the OpenMP 5.1 C/C++
  ! and Fortran definitions.
  Integer, Parameter :: omp_interop_kind = c_intptr_t
  Integer(omp_interop_kind), Parameter :: omp_interop_none = 0
  Integer(c_int), Parameter :: omp_ipr_fr_id = -1
  Integer(c_int), Parameter :: omp_ipr_targetsync = -9

  Interface
    Type(c_ptr) Function omp_get_interop_ptr(interop, property_id, ret_code) &
        & Bind(C, name='omp_get_interop_ptr')
      Import :: c_ptr, c_int, c_intptr_t
      Integer(c_intptr_t), Value :: interop
      Integer(c_int), Value :: property_id
      Integer(c_int) :: ret_code
    End Function omp_get_interop_ptr
    Integer(c_intptr_t) Function omp_get_interop_int(interop, property_id, ret_code) &
        & Bind(C, name='omp_get_interop_int')
      Import :: c_int, c_intptr_t
      Integer(c_intptr_t), Value :: interop
      Integer(c_int), Value :: property_id
      Integer(c_int) :: ret_code
    End Function omp_get_interop_int
  End Interface

  Integer(c_int), Parameter :: hipStreamNonBlocking = 1
  Integer(c_int), Parameter :: hipEventDisableTiming = 2
  Integer(c_int), Parameter :: HIPBLAS_OP_N = 111

  Interface
    Integer(c_int) Function hipStreamCreate(stream) Bind(C, name='hipStreamCreate')
      Import :: c_int, c_ptr
      Type(c_ptr) :: stream
    End Function hipStreamCreate
    Integer(c_int) Function hipStreamCreateWithFlags(stream, flags) &
        & Bind(C, name='hipStreamCreateWithFlags')
      Import :: c_int, c_ptr
      Type(c_ptr) :: stream
      Integer(c_int), Value :: flags
    End Function hipStreamCreateWithFlags
    Integer(c_int) Function hipStreamSynchronize(stream) Bind(C, name='hipStreamSynchronize')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: stream
    End Function hipStreamSynchronize
    Integer(c_int) Function hipStreamDestroy(stream) Bind(C, name='hipStreamDestroy')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: stream
    End Function hipStreamDestroy
    Integer(c_int) Function hipEventCreateWithFlags(event, flags) &
        & Bind(C, name='hipEventCreateWithFlags')
      Import :: c_int, c_ptr
      Type(c_ptr) :: event
      Integer(c_int), Value :: flags
    End Function hipEventCreateWithFlags
    Integer(c_int) Function hipEventRecord(event, stream) Bind(C, name='hipEventRecord')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: event, stream
    End Function hipEventRecord
    Integer(c_int) Function hipEventDestroy(event) Bind(C, name='hipEventDestroy')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: event
    End Function hipEventDestroy
    Integer(c_int) Function hipStreamWaitEvent(stream, event, flags) &
        & Bind(C, name='hipStreamWaitEvent')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: stream, event
      Integer(c_int), Value :: flags
    End Function hipStreamWaitEvent
    Integer(c_int) Function hipblasCreate(handle) Bind(C, name='hipblasCreate')
      Import :: c_int, c_ptr
      Type(c_ptr) :: handle
    End Function hipblasCreate
    Integer(c_int) Function hipblasDestroy(handle) Bind(C, name='hipblasDestroy')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: handle
    End Function hipblasDestroy
    Integer(c_int) Function hipblasSetStream(handle, stream) Bind(C, name='hipblasSetStream')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: handle, stream
    End Function hipblasSetStream
    Integer(c_int) Function hipblasDcopy(handle, n, x, incx, y, incy) Bind(C, name='hipblasDcopy')
      Import :: c_int, c_ptr
      Type(c_ptr), Value :: handle, x, y
      Integer(c_int), Value :: n, incx, incy
    End Function hipblasDcopy
    Integer(c_int) Function hipblasDgemm(handle, transa, transb, m, n, k, alpha, a, lda, b, ldb, &
        & beta, c, ldc) Bind(C, name='hipblasDgemm')
      Import :: c_int, c_ptr, c_double
      Type(c_ptr), Value :: handle, a, b, c
      Integer(c_int), Value :: transa, transb, m, n, k, lda, ldb, ldc
      Real(c_double), Intent(in) :: alpha, beta
    End Function hipblasDgemm
  End Interface

#if defined(PROBE_C_SHIM)
  ! interop_shim.c issues the interop directives for compilers whose Fortran front end cannot.
  Interface
    Subroutine probe_interop_init(obj) Bind(C, name='probe_interop_init')
      Import :: c_intptr_t
      Integer(c_intptr_t) :: obj
    End Subroutine probe_interop_init
    Subroutine probe_interop_use(obj, q) Bind(C, name='probe_interop_use')
      Import :: c_intptr_t, c_int
      Integer(c_intptr_t), Value :: obj
      Integer(c_int) :: q
    End Subroutine probe_interop_use
    Subroutine probe_interop_destroy(obj) Bind(C, name='probe_interop_destroy')
      Import :: c_intptr_t
      Integer(c_intptr_t) :: obj
    End Subroutine probe_interop_destroy
  End Interface
#endif

Contains

  Subroutine check(status, label)
    ! Stop with exit status 4 when a HIP or hipBLAS call fails.
    Use, Intrinsic :: iso_fortran_env, Only: output_unit
    Integer(c_int), Intent(in) :: status
    Character(*), Intent(in) :: label
    If ( status /= 0 ) Then
      Write(output_unit,"(a,1x,a,1x,i0)") 'XNET_INTEROP_PROBE error', label, status
      Flush(output_unit)
      Stop 4
    EndIf
  End Subroutine check

  Function ptr_hex(p) Result(text)
    Use, Intrinsic :: iso_c_binding, Only: c_associated
    Type(c_ptr), Intent(in) :: p
    Character(len=18) :: text
    Write(text,"('0x',z16.16)") Transfer(p, 0_c_intptr_t)
  End Function ptr_hex

  Subroutine init_interop(iobj, ts, report)
    ! Create the interop object and read its targetsync stream. A null targetsync with a success
    ! return code is the HIP null stream and is usable; a missing object or a failed query is not.
    Use, Intrinsic :: iso_fortran_env, Only: output_unit
    Use, Intrinsic :: iso_c_binding, Only: c_associated
    ! Volatile: CCE 21.0.4 at -O2 inlines this routine and folds iobj to omp_interop_none after
    ! the init directive, dropping the targetsync query (issue 305, job 6122111).
    Integer(omp_interop_kind), Volatile, Intent(inout) :: iobj
    Type(c_ptr), Intent(out) :: ts
    Logical, Intent(in) :: report
    Integer(c_int) :: rc, rc_fr
    Integer(c_intptr_t) :: fr_id
    Logical :: available

#if defined(PROBE_C_SHIM)
    Call probe_interop_init(iobj)
#else
    !$omp interop init(prefer_type("hip"), targetsync: iobj)
#endif
    available = ( iobj /= omp_interop_none )
    ts = c_null_ptr
    rc = -1
    fr_id = -1
    If ( available ) Then
      ts = omp_get_interop_ptr(iobj, omp_ipr_targetsync, rc)
      fr_id = omp_get_interop_int(iobj, omp_ipr_fr_id, rc_fr)
      available = ( rc == 0 )
    EndIf
    If ( report .or. .not. available ) Then
#if defined(PROBE_C_SHIM)
      Write(output_unit,"(a)") 'XNET_INTEROP_PROBE interop_directives c_shim'
#else
      Write(output_unit,"(a)") 'XNET_INTEROP_PROBE interop_directives fortran'
#endif
      Write(output_unit,"(a,1x,l1)") 'XNET_INTEROP_PROBE interop_available', available
      Write(output_unit,"(a,1x,i0)") 'XNET_INTEROP_PROBE interop_rc', rc
      Write(output_unit,"(a,1x,i0)") 'XNET_INTEROP_PROBE interop_fr_id', fr_id
      Write(output_unit,"(a,1x,a)") 'XNET_INTEROP_PROBE targetsync', ptr_hex(ts)
      Write(output_unit,"(a,1x,l1)") 'XNET_INTEROP_PROBE targetsync_is_null', .not. c_associated(ts)
    EndIf
    If ( .not. available ) Then
      Flush(output_unit)
      Stop 3
    EndIf
  End Subroutine init_interop

End Module interop_probe_api


Program interop_probe
  Use, Intrinsic :: iso_c_binding, Only: c_int, c_double, c_ptr, c_null_ptr, c_loc, c_associated, &
    & c_intptr_t
  Use, Intrinsic :: iso_fortran_env, Only: output_unit
  Use omp_lib, Only: omp_get_wtime, omp_is_initial_device, omp_get_default_device, &
    & omp_get_mapped_ptr
  Use interop_probe_api
  Implicit None

  Integer, Parameter :: dp = c_double
  Integer, Parameter :: n = 4096

  Real(dp), Target :: x(n), y(n), z(n), sink(n)
  Real(dp), Allocatable, Target :: a(:,:), b(:,:), c(:,:)
  Integer(c_int), Target :: q = 1 ! Dependence locator, as gpu_queue in XNet
  Integer(omp_interop_kind), Volatile :: iobj ! See init_interop

  Character(len=32) :: form, stream_kind, argument
  Integer :: delay, ngen, nd, istat, g, i, k, nbad, dev
  Integer :: stale_generations, bad_elements, first_stale, stale_timed
  Logical :: offloaded, bridge, per_call, hand_in, hand_out
  Real(dp) :: gval, s, t0, t1, t2, enqueue_time, join_time, first_enqueue, first_join
  Type(c_ptr) :: ls, ts, handle, e_in, e_out, dx, dy, da, db, dc

  ! Arguments
  delay = 20000
  ngen = 10
  nd = 512
  If ( command_argument_count() < 2 ) Stop 2
  Call get_command_argument(1, form)
  Call get_command_argument(2, stream_kind)
  If ( command_argument_count() >= 3 ) Then
    Call get_command_argument(3, argument)
    Read(argument,*,iostat=istat) delay
    If ( istat /= 0 ) Stop 2
  EndIf
  If ( command_argument_count() >= 4 ) Then
    Call get_command_argument(4, argument)
    Read(argument,*,iostat=istat) ngen
    If ( istat /= 0 ) Stop 2
  EndIf
  If ( command_argument_count() >= 5 ) Then
    Call get_command_argument(5, argument)
    Read(argument,*,iostat=istat) nd
    If ( istat /= 0 ) Stop 2
  EndIf
  Select Case ( form )
  Case ( 'sync' )
    bridge = .false.
  Case ( 'bridge', 'bridge_no_in', 'bridge_no_out', 'bridge_per_call' )
    bridge = .true.
  Case Default
    Stop 2
  End Select
  If ( stream_kind /= 'blocking' .and. stream_kind /= 'nonblocking' ) Stop 2
  If ( delay < 1 .or. ngen < 2 .or. nd < 1 ) Stop 2
  per_call = ( form == 'bridge_per_call' )
  hand_in = ( form /= 'bridge_no_in' )
  hand_out = ( form /= 'bridge_no_out' )

  Write(output_unit,"(a,2(1x,a))") 'XNET_INTEROP_PROBE form', Trim(form), Trim(stream_kind)
  Write(output_unit,"(a,3(1x,i0))") 'XNET_INTEROP_PROBE delay_generations_dgemm', delay, ngen, nd

  offloaded = .false.
  !$omp target map(from:offloaded)
  offloaded = .not. omp_is_initial_device()
  !$omp end target
  Write(output_unit,"(a,1x,l1)") 'XNET_INTEROP_PROBE offloaded', offloaded

  ! Data, mapped once for the whole run
  Allocate (a(nd,nd), b(nd,nd), c(nd,nd))
  a = 1.0e-3_dp
  b = 1.0e-3_dp
  c = 0.0_dp
  x = 0.0_dp
  y = 0.0_dp
  z = -1.0_dp
  sink = 0.0_dp
  !$omp target enter data map(to:x,y,z,sink,a,b,c)
  dev = omp_get_default_device()
  dx = omp_get_mapped_ptr(c_loc(x), dev)
  dy = omp_get_mapped_ptr(c_loc(y), dev)
  da = omp_get_mapped_ptr(c_loc(a), dev)
  db = omp_get_mapped_ptr(c_loc(b), dev)
  dc = omp_get_mapped_ptr(c_loc(c), dev)

  ! Library stream and handle, created as XNet creates its own (blocking) or non-blocking
  ls = c_null_ptr
  If ( stream_kind == 'blocking' ) Then
    Call check(hipStreamCreate(ls), 'hipStreamCreate')
  Else
    Call check(hipStreamCreateWithFlags(ls, hipStreamNonBlocking), 'hipStreamCreateWithFlags')
  EndIf
  Call check(hipblasCreate(handle), 'hipblasCreate')
  Call check(hipblasSetStream(handle, ls), 'hipblasSetStream')
  Call check(hipEventCreateWithFlags(e_in, hipEventDisableTiming), 'hipEventCreateWithFlags')
  Call check(hipEventCreateWithFlags(e_out, hipEventDisableTiming), 'hipEventCreateWithFlags')
  Write(output_unit,"(a,1x,a)") 'XNET_INTEROP_PROBE library_stream', ptr_hex(ls)

  ts = c_null_ptr
  iobj = omp_interop_none
  If ( bridge .and. .not. per_call ) Call init_interop(iobj, ts, .true.)

  stale_generations = 0
  stale_timed = 0
  bad_elements = 0
  first_stale = 0
  enqueue_time = 0.0_dp
  join_time = 0.0_dp
  first_enqueue = 0.0_dp
  first_join = 0.0_dp

  Do g = 1, ngen
    gval = Real(g, dp)

    ! A per-call object from the previous generation is destroyed after that generation's join.
    If ( per_call .and. iobj /= omp_interop_none ) Then
#if defined(PROBE_C_SHIM)
      Call probe_interop_destroy(iobj)
#else
      !$omp interop destroy(iobj)
#endif
      iobj = omp_interop_none
    EndIf

    t0 = omp_get_wtime()
    If ( per_call ) Call init_interop(iobj, ts, g == 1)

    ! 1. Producer: fixed arithmetic delay per element, then publish the generation in x.
    !$omp target teams distribute parallel do nowait depend(inout:q) private(s,k) firstprivate(gval)
    Do i = 1, n
      s = 1.0_dp + Real(i,dp)*1.0e-6_dp
      Do k = 1, delay
        s = sqrt(s + 1.0_dp)
      EndDo
      sink(i) = s
      x(i) = gval
    EndDo
    !$omp end target teams distribute parallel do

    ! 2. Handoff into the library stream. The controls drop only the interop use, so ordering
    ! that comes from the HIP events alone (for example through the null stream) shows as a
    ! control that is not detected.
    If ( .not. bridge ) Then
      !$omp taskwait depend(inout:q)
    Else
      If ( hand_in ) Then
#if defined(PROBE_C_SHIM)
        Call probe_interop_use(iobj, q)
#else
        !$omp interop use(iobj) depend(inout:q) nowait
#endif
      EndIf
      Call check(hipEventRecord(e_in, ts), 'hipEventRecord(in)')
      Call check(hipStreamWaitEvent(ls, e_in, 0), 'hipStreamWaitEvent(in)')
    EndIf

    ! 3. Library: dgemm on scratch matrices (delay), then y = x.
    Call check(hipblasDgemm(handle, HIPBLAS_OP_N, HIPBLAS_OP_N, nd, nd, nd, 1.0_dp, da, nd, &
      & db, nd, 0.0_dp, dc, nd), 'hipblasDgemm')
    Call check(hipblasDcopy(handle, n, dx, 1, dy, 1), 'hipblasDcopy')

    ! 4. Handoff back to the OpenMP queue.
    If ( .not. bridge ) Then
      Call check(hipStreamSynchronize(ls), 'hipStreamSynchronize(library)')
    Else
      Call check(hipEventRecord(e_out, ls), 'hipEventRecord(out)')
      Call check(hipStreamWaitEvent(ts, e_out, 0), 'hipStreamWaitEvent(out)')
      If ( hand_out ) Then
#if defined(PROBE_C_SHIM)
        Call probe_interop_use(iobj, q)
#else
        !$omp interop use(iobj) depend(inout:q) nowait
#endif
      EndIf
    EndIf

    ! 5. Consumer: z = y.
    !$omp target teams distribute parallel do nowait depend(inout:q)
    Do i = 1, n
      z(i) = y(i)
    EndDo
    !$omp end target teams distribute parallel do
    t1 = omp_get_wtime()

    ! 6. Join and read the result. The controls may leave library work outstanding, so the
    ! library stream is synchronized too before the next generation reuses the arrays.
    !$omp taskwait depend(inout:q)
    Call check(hipStreamSynchronize(ls), 'hipStreamSynchronize(join)')
    !$omp target update from(z)
    t2 = omp_get_wtime()

    nbad = Count(z /= gval)
    If ( nbad > 0 ) Then
      stale_generations = stale_generations + 1
      bad_elements = bad_elements + nbad
      If ( first_stale == 0 ) first_stale = g
      If ( g > 1 ) stale_timed = stale_timed + 1
    EndIf
    If ( g == 1 ) Then
      first_enqueue = t1 - t0
      first_join = t2 - t0
    Else
      enqueue_time = enqueue_time + (t1 - t0)
      join_time = join_time + (t2 - t0)
    EndIf
  EndDo

  If ( iobj /= omp_interop_none ) Then
#if defined(PROBE_C_SHIM)
    Call probe_interop_destroy(iobj)
#else
    !$omp interop destroy(iobj)
#endif
  EndIf
  !$omp target update from(sink)
  !$omp target exit data map(delete:x,y,z,sink,a,b,c)
  Call check(hipEventDestroy(e_in), 'hipEventDestroy')
  Call check(hipEventDestroy(e_out), 'hipEventDestroy')
  Call check(hipblasDestroy(handle), 'hipblasDestroy')
  Call check(hipStreamDestroy(ls), 'hipStreamDestroy')

  Write(output_unit,"(a,2(1x,es12.5))") 'XNET_INTEROP_PROBE first_generation_enqueue_join', &
    & first_enqueue, first_join
  Write(output_unit,"(a,2(1x,es12.5))") 'XNET_INTEROP_PROBE enqueue_join_seconds', &
    & enqueue_time, join_time
  Write(output_unit,"(a,3(1x,i0))") 'XNET_INTEROP_PROBE stale_generations_elements_first', &
    & stale_generations, bad_elements, first_stale
  ! Stale generations among 2..ngen, the generations the times cover.
  Write(output_unit,"(a,1x,i0)") 'XNET_INTEROP_PROBE stale_timed_generations', stale_timed
  Write(output_unit,"(a,1x,es12.5)") 'XNET_INTEROP_PROBE sink_sum', Sum(sink)
  If ( stale_generations == 0 ) Then
    Write(output_unit,"(a)") 'XNET_INTEROP_PROBE ordered PASS'
  Else
    Write(output_unit,"(a)") 'XNET_INTEROP_PROBE ordered FAIL'
    Flush(output_unit)
    Stop 1
  EndIf

End Program interop_probe
