/* Host stand-ins for the HIP and hipBLAS entry points used by interop_probe.F90.
 *
 * They let the probe build and run on a machine without ROCm (issue 305). Streams and events are
 * dummy handles and every call succeeds at once, so only the probe's argument handling, sync form
 * and interop-unavailable path are meaningful in such a build.
 */
#include <stddef.h>

static int dummy_stream[4];
static int dummy_event[4];
static int dummy_handle;
static int next_stream;
static int next_event;

int hipStreamCreate(void **stream) {
  *stream = &dummy_stream[next_stream++ % 4];
  return 0;
}

int hipStreamCreateWithFlags(void **stream, unsigned int flags) {
  (void)flags;
  return hipStreamCreate(stream);
}

int hipStreamSynchronize(void *stream) { (void)stream; return 0; }
int hipStreamDestroy(void *stream) { (void)stream; return 0; }

int hipEventCreateWithFlags(void **event, unsigned int flags) {
  (void)flags;
  *event = &dummy_event[next_event++ % 4];
  return 0;
}

int hipEventRecord(void *event, void *stream) { (void)event; (void)stream; return 0; }
int hipEventDestroy(void *event) { (void)event; return 0; }

int hipStreamWaitEvent(void *stream, void *event, unsigned int flags) {
  (void)stream; (void)event; (void)flags;
  return 0;
}

int hipblasCreate(void **handle) {
  *handle = &dummy_handle;
  return 0;
}

int hipblasDestroy(void *handle) { (void)handle; return 0; }
int hipblasSetStream(void *handle, void *stream) { (void)handle; (void)stream; return 0; }

int hipblasDcopy(void *handle, int n, const double *x, int incx, double *y, int incy) {
  (void)handle;
  for (int i = 0; i < n; ++i) y[(size_t)i * incy] = x[(size_t)i * incx];
  return 0;
}

int hipblasDgemm(void *handle, int transa, int transb, int m, int n, int k, const double *alpha,
                 const double *a, int lda, const double *b, int ldb, const double *beta, double *c,
                 int ldc) {
  (void)handle; (void)transa; (void)transb; (void)m; (void)n; (void)k; (void)alpha;
  (void)a; (void)lda; (void)b; (void)ldb; (void)beta; (void)c; (void)ldc;
  return 0;
}
