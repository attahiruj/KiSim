/* The part of co-simulation that ngspice calls most: the value of a source named vx<n>, many
   times a time step. The same in Python costs about eight times the whole run's speed.
   See kisim/engine/native.py. */
#include <stdlib.h>

#ifdef _WIN32
__declspec(dllexport)
#endif
int kisim_source(double *value, double time, char *name, int id, void *table) {
    *value = ((const double *)table)[atoi(name + 2)];
    return 0;
}
