/* FMI 2.0 Co-Simulation adapter for the steady DC feeder in dc_feeder.py. */
#include "fmi2Functions.h"
#include "bench.h"
#include <math.h>
#include <string.h>

typedef enum { INSTANTIATED, INITIALIZING, RUNNING, TERMINATED } Mode;

typedef struct {
    fmi2CallbackFreeMemory free_memory;
    Mode mode;
    double source_v;
    double load_w;
} Feeder;

const char *fmi2GetVersion(void) { return fmi2Version; }
const char *fmi2GetTypesPlatform(void) { return fmi2TypesPlatform; }

fmi2Component fmi2Instantiate(fmi2String name, fmi2Type type, fmi2String guid,
    fmi2String resources, const fmi2CallbackFunctions *callbacks,
    fmi2Boolean visible, fmi2Boolean logging)
{
    (void)resources;
    (void)visible;
    (void)logging;
    if (!name || !*name || type != fmi2CoSimulation || !guid || strcmp(guid, INSTANCE_GUID)
        || !callbacks || !callbacks->allocateMemory || !callbacks->freeMemory) {
        return NULL;
    }
    Feeder *bench = callbacks->allocateMemory(1, sizeof(Feeder));
    if (bench) {
        bench->free_memory = callbacks->freeMemory;
        fmi2Reset(bench);
    }
    return bench;
}

void fmi2FreeInstance(fmi2Component component)
{
    Feeder *bench = component;
    if (bench) bench->free_memory(bench);
}

fmi2Status fmi2SetDebugLogging(fmi2Component component, fmi2Boolean logging,
    size_t count, const fmi2String categories[])
{
    (void)logging;
    (void)categories;
    return component && !count ? fmi2OK : fmi2Error;
}

fmi2Status fmi2Reset(fmi2Component component)
{
    Feeder *bench = component;
    if (!bench) return fmi2Error;
    bench->source_v = SOURCE_V;
    bench->load_w = LOAD_W;
    bench->mode = INSTANTIATED;
    return fmi2OK;
}

fmi2Status fmi2SetupExperiment(fmi2Component component, fmi2Boolean tolerance_defined,
    fmi2Real tolerance, fmi2Real start, fmi2Boolean stop_defined, fmi2Real stop)
{
    Feeder *bench = component;
    if (!bench || bench->mode != INSTANTIATED || !isfinite(start)
        || (tolerance_defined && (!isfinite(tolerance) || tolerance <= 0))
        || (stop_defined && (!isfinite(stop) || stop <= start))) return fmi2Error;
    return fmi2OK;
}

static fmi2Status transition(Feeder *bench, Mode before, Mode after)
{
    if (!bench || bench->mode != before) return fmi2Error;
    bench->mode = after;
    return fmi2OK;
}

fmi2Status fmi2EnterInitializationMode(fmi2Component c)
{
    return transition(c, INSTANTIATED, INITIALIZING);
}
fmi2Status fmi2ExitInitializationMode(fmi2Component c)
{
    return transition(c, INITIALIZING, RUNNING);
}
fmi2Status fmi2Terminate(fmi2Component c)
{
    return transition(c, RUNNING, TERMINATED);
}

fmi2Status fmi2SetReal(fmi2Component component, const fmi2ValueReference vr[],
    size_t count, const fmi2Real values[])
{
    Feeder *bench = component;
    if (!bench || bench->mode == TERMINATED || (count && (!vr || !values))) return fmi2Error;
    double voltage = bench->source_v;
    double watts = bench->load_w;
    for (size_t i = 0; i < count; i++) {
        if (!isfinite(values[i])) return fmi2Error;
        switch (vr[i]) {
        case 0:
            if (values[i] < SOURCE_V_MIN || values[i] > SOURCE_V_MAX) return fmi2Error;
            voltage = values[i];
            break;
        case 1:
            if (values[i] < LOAD_W_MIN || values[i] > LOAD_W_MAX) return fmi2Error;
            watts = values[i];
            break;
        default:
            return fmi2Error;
        }
    }
    bench->source_v = voltage;
    bench->load_w = watts;
    return fmi2OK;
}

fmi2Status fmi2GetReal(fmi2Component component, const fmi2ValueReference vr[],
    size_t count, fmi2Real values[])
{
    Feeder *bench = component;
    if (!bench || (count && (!vr || !values))) return fmi2Error;
    const double voltage = bench->source_v;
    const double watts = bench->load_w;
    const double length_factor = 2 * ONE_WAY_M * COPPER_RESISTIVITY;
    const double resistance = length_factor / AREA_MM2;
    const double input_watts = watts / EFFICIENCY;
    const double discriminant = voltage * voltage - 4 * resistance * input_watts;
    if (discriminant < 0) return fmi2Error;
    const double current = 2 * input_watts / (voltage + sqrt(discriminant));
    const double allowed_voltage = voltage * ALLOWED_DROP_FRACTION;
    const double fields[] = {
        voltage, watts, resistance, current, watts / RAIL_V,
        voltage - current * resistance, voltage * current,
        current * current * resistance, input_watts - watts,
        length_factor * input_watts / (allowed_voltage * (voltage - allowed_voltage))
    };
    for (size_t i = 0; i < count; i++) {
        if (vr[i] >= sizeof(fields) / sizeof(fields[0])) return fmi2Error;
        values[i] = fields[vr[i]];
    }
    return fmi2OK;
}

fmi2Status fmi2DoStep(fmi2Component component, fmi2Real time, fmi2Real step, fmi2Boolean no_state)
{
    (void)no_state;
    Feeder *bench = component;
    /* With no continuous states the operating point has no integration error. */
    return bench && bench->mode == RUNNING && isfinite(time) && isfinite(step) && step > 0
        ? fmi2OK : fmi2Error;
}

/* These FMI entry points are present for host loaders. The XML declares none
   of their optional capabilities, and every model variable is Real. */
#define NO_GET(suffix, type) \
fmi2Status fmi2Get##suffix(fmi2Component c, const fmi2ValueReference vr[], size_t n, type v[]) \
{ (void)vr; (void)v; return c && !n ? fmi2OK : fmi2Error; }
#define NO_SET(suffix, type) \
fmi2Status fmi2Set##suffix(fmi2Component c, const fmi2ValueReference vr[], size_t n, const type v[]) \
{ (void)vr; (void)v; return c && !n ? fmi2OK : fmi2Error; }
NO_GET(Integer, fmi2Integer)
NO_GET(Boolean, fmi2Boolean)
NO_GET(String, fmi2String)
NO_SET(Integer, fmi2Integer)
NO_SET(Boolean, fmi2Boolean)
NO_SET(String, fmi2String)

#define REJECT_0(function) \
fmi2Status function(fmi2Component c) { (void)c; return fmi2Error; }
#define REJECT_1(function, type) \
fmi2Status function(fmi2Component c, type a) { (void)c; (void)a; return fmi2Error; }
#define REJECT_2(function, type1, type2) \
fmi2Status function(fmi2Component c, type1 a, type2 b) \
{ (void)c; (void)a; (void)b; return fmi2Error; }
#define REJECT_3(function, type1, type2, type3) \
fmi2Status function(fmi2Component c, type1 a, type2 b, type3 d) \
{ (void)c; (void)a; (void)b; (void)d; return fmi2Error; }
#define REJECT_4(function, type1, type2, type3, type4) \
fmi2Status function(fmi2Component c, type1 a, type2 b, type3 d, type4 e) \
{ (void)c; (void)a; (void)b; (void)d; (void)e; return fmi2Error; }

REJECT_1(fmi2GetFMUstate, fmi2FMUstate *)
REJECT_1(fmi2SetFMUstate, fmi2FMUstate)
REJECT_1(fmi2FreeFMUstate, fmi2FMUstate *)
REJECT_2(fmi2SerializedFMUstateSize, fmi2FMUstate, size_t *)
REJECT_3(fmi2SerializeFMUstate, fmi2FMUstate, fmi2Byte *, size_t)
REJECT_3(fmi2DeSerializeFMUstate, const fmi2Byte *, size_t, fmi2FMUstate *)
REJECT_4(fmi2SetRealInputDerivatives, const fmi2ValueReference *, size_t,
         const fmi2Integer *, const fmi2Real *)
REJECT_4(fmi2GetRealOutputDerivatives, const fmi2ValueReference *, size_t,
         const fmi2Integer *, fmi2Real *)
REJECT_0(fmi2CancelStep)
REJECT_2(fmi2GetStatus, fmi2StatusKind, fmi2Status *)
REJECT_2(fmi2GetRealStatus, fmi2StatusKind, fmi2Real *)
REJECT_2(fmi2GetIntegerStatus, fmi2StatusKind, fmi2Integer *)
REJECT_2(fmi2GetBooleanStatus, fmi2StatusKind, fmi2Boolean *)
REJECT_2(fmi2GetStringStatus, fmi2StatusKind, fmi2String *)

fmi2Status fmi2GetDirectionalDerivative(fmi2Component c,
    const fmi2ValueReference unknown[], size_t unknown_count,
    const fmi2ValueReference known[], size_t known_count,
    const fmi2Real direction[], fmi2Real derivative[])
{
    (void)c; (void)unknown; (void)unknown_count; (void)known; (void)known_count;
    (void)direction; (void)derivative;
    return fmi2Error;
}
