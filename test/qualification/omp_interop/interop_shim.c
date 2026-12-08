/* C shim for the OpenMP interop directives used by interop_probe.F90 (issue 305).
 *
 * amdflang (ROCm 7.2.0 to 10.0.0) rejects depend on interop use and destroy and does not lower
 * the interop construct, while amdclang from the same ROCm accepts it. Built with the C compiler
 * of the same family as the Fortran compiler, this links one OpenMP runtime, so the dependence
 * on the Fortran queue variable q matches the Fortran target tasks' depend(inout:q).
 */
#include <omp.h>

void probe_interop_init(omp_interop_t *obj) {
  omp_interop_t local = omp_interop_none;
#pragma omp interop init(prefer_type("hip"), targetsync: local)
  *obj = local;
}

void probe_interop_use(omp_interop_t obj, int *q) {
#pragma omp interop use(obj) depend(inout: q[0]) nowait
}

void probe_interop_destroy(omp_interop_t *obj) {
  omp_interop_t local = *obj;
#pragma omp interop destroy(local)
  *obj = omp_interop_none;
}
