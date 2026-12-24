/* simavr's own makefile generates this. */
#ifndef __SIM_CORE_DECL_H__
#define __SIM_CORE_DECL_H__
#include "sim_core_config.h"
extern avr_kind_t mega328, tiny85, mega2560;
extern avr_kind_t *avr_kind[];
#ifdef AVR_KIND_DECL
avr_kind_t *avr_kind[] = { &mega328, &tiny85, &mega2560, NULL };
#endif
#endif
