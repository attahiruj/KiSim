/* The parts of co-simulation that ngspice calls most. See kisim/engine/ngspice.py. */
#include <stdlib.h>

#include "kisim.h"

/* Raise with every change to what Python calls, in kisim/native.py too */
#define VERSION 1

EXPORT int kisim_version(void) {
    return VERSION;
}

/* Given the time and the next step's length, returns the length to take instead */
typedef double (*step_listener)(double time, double step);
static step_listener on_step;

/* The value of a source named vx<n>, asked for many times a time step */
EXPORT int kisim_source(double *value, double time, char *name, int id, void *table) {
    *value = ((const double *)table)[atoi(name + 2)];
    return 0;
}

/* ngspice cannot be told to stop calling kisim_sync, so without a listener it does nothing.
   Set it only while ngspice is halted. */
EXPORT void kisim_set_listener(step_listener listener) {
    on_step = listener;
}

/* Called several times a time step. Location 0 is after a step was accepted and sent to
   KiSim, before the next one; only then is the listener, which is Python, called. */
EXPORT int kisim_sync(double time, double *step, double old, int redo, int id, int location,
                      void *table) {
    if (on_step && location == 0 && !redo)
        *step = on_step(time, *step);
    return 0;
}
