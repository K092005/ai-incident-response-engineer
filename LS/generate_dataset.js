// Synthetic dataset generator for "AI Incident Response Engineer" capstone.
// Produces 6 linked CSVs matching the schema in DataSet 1.docx:
//   metrics_processed.csv, logs_processed.csv, traces_processed.csv,
//   dependency_edges.csv, multimodal_features.csv, labels.csv
// Deterministic (seeded RNG) so it can be regenerated / regraded identically.

const fs = require('fs');
const path = require('path');

const OUT_DIR = path.join(__dirname, 'DATA');
if (!fs.existsSync(OUT_DIR)) fs.mkdirSync(OUT_DIR, { recursive: true });

// ---------- seeded RNG ----------
function mulberry32(seed) {
  return function () {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rng = mulberry32(20260912);
const rand = () => rng();
const randInt = (min, max) => Math.floor(rand() * (max - min + 1)) + min;
const randRange = (min, max) => rand() * (max - min) + min;
const choice = (arr) => arr[randInt(0, arr.length - 1)];
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// ---------- topology ----------
const SERVICES = ['frontend', 'api_gateway', 'order', 'payment', 'inventory', 'database'];
const EDGES = [
  ['frontend', 'api_gateway', '/api', 60],
  ['api_gateway', 'order', '/orders', 70],
  ['order', 'payment', '/payments/charge', 100],
  ['order', 'inventory', '/inventory/reserve', 80],
  ['payment', 'database', '/db/query', 40],
  ['inventory', 'database', '/db/query', 35],
];
const BASELINES = {
  frontend:    { cpu: [15, 25], memory: [25, 35], latency: [40, 80],   error: [0, 1] },
  api_gateway: { cpu: [20, 30], memory: [30, 40], latency: [30, 60],   error: [0, 1] },
  order:       { cpu: [25, 35], memory: [35, 45], latency: [60, 120],  error: [0, 1.5] },
  payment:     { cpu: [30, 40], memory: [40, 50], latency: [80, 150],  error: [0, 1.5] },
  inventory:   { cpu: [25, 35], memory: [35, 45], latency: [50, 100],  error: [0, 1.5] },
  database:    { cpu: [35, 45], memory: [45, 55], latency: [20, 50],   error: [0, 1] },
};
const DOWNSTREAM_MAP = {
  database:    [{ s: 'payment', lag: 1 }, { s: 'inventory', lag: 1 }, { s: 'order', lag: 2 }, { s: 'api_gateway', lag: 3 }, { s: 'frontend', lag: 4 }],
  payment:     [{ s: 'order', lag: 1 }, { s: 'api_gateway', lag: 2 }, { s: 'frontend', lag: 3 }],
  inventory:   [{ s: 'order', lag: 1 }, { s: 'api_gateway', lag: 2 }, { s: 'frontend', lag: 3 }],
  order:       [{ s: 'api_gateway', lag: 1 }, { s: 'frontend', lag: 2 }],
  api_gateway: [{ s: 'frontend', lag: 1 }],
};
const ROOT_CANDIDATES = ['database', 'payment', 'inventory', 'order', 'api_gateway'];

// ---------- fault catalogue (Section 8.1 of project explanation) ----------
const FAULTS = [
  { code: 'CPU',     name: 'CPU_SATURATION',    indicator: 'cpu',                 amp: { cpu: 55, memory: 5,  latencyMult: 1.6, errorAdd: 3 } },
  { code: 'MEMORY',  name: 'MEMORY_LEAK',       indicator: 'memory',              amp: { cpu: 10, memory: 45, latencyMult: 1.3, errorAdd: 2 } },
  { code: 'DATABASE',name: 'DATABASE_FAILURE',  indicator: 'db_connection',       amp: { cpu: 15, memory: 5,  latencyMult: 4.0, errorAdd: 30 } },
  { code: 'DELAY',   name: 'NETWORK_DELAY',     indicator: 'network_latency',     amp: { cpu: 0,  memory: 0,  latencyMult: 3.0, errorAdd: 10 } },
  { code: 'CRASH',   name: 'SERVICE_CRASH',     indicator: 'service_unavailable', amp: { cpu: -20, memory: -10, latencyMult: 6.0, errorAdd: 85 } },
  { code: 'DEPLOY',  name: 'BAD_DEPLOYMENT',    indicator: 'deployment_exception',amp: { cpu: 8,  memory: 5,  latencyMult: 1.3, errorAdd: 25 } },
  { code: 'CONFIG',  name: 'CONFIG_ERROR',      indicator: 'config_error',        amp: { cpu: 3,  memory: 2,  latencyMult: 1.15, errorAdd: 15 } },
];

const NUM_CASES = 60;
const WINDOW = 30; // minutes per case
const BASE_DATE = new Date('2026-09-01T09:00:00Z');

function fmtTime(d) {
  return d.toISOString().slice(0, 19).replace('T', ' ');
}

// log templates: [event_id, log_level, log_template, messageFn(ctx), is_error, is_exception, is_timeout]
function rootTemplates(fault, ctx) {
  switch (fault.code) {
    case 'CPU':
      return ctx.intensity > 0.75
        ? [['E110', 'ERROR', 'CPU saturation critical', `CPU usage reached ${ctx.cpu.toFixed(0)}%, request queue growing`, 1, 0, 0]]
        : [['E109', 'WARN', 'High CPU utilization', `CPU usage at ${ctx.cpu.toFixed(0)}%, thread pool under pressure`, 0, 0, 0]];
    case 'MEMORY':
      if (ctx.intensity > 0.85) return [['E121', 'ERROR', 'Container OOM killed', 'Container killed (OOMKilled), restarting pod', 1, 1, 0]];
      if (ctx.intensity > 0.55) return [['E120', 'ERROR', 'OutOfMemoryError', 'OutOfMemoryError: Java heap space', 1, 1, 0]];
      return [['E119', 'WARN', 'Memory usage high', `Memory usage at ${ctx.memory.toFixed(0)}%`, 0, 0, 0]];
    case 'DATABASE':
      return [['E102', 'ERROR', 'DB connection failed', 'Connection pool exhausted, 0 available connections', 1, 0, 1],
              ['E103', 'ERROR', 'DB connection timeout', `Database connection timeout after ${ctx.latency.toFixed(0)}ms`, 1, 0, 1]][randInt(0, 1)];
    case 'DELAY':
      return ctx.intensity > 0.6
        ? [['E131', 'ERROR', 'Request timeout', 'Request timed out after 3 retries', 1, 0, 1]]
        : [['E130', 'WARN', 'Network latency spike', `Upstream call latency increased to ${ctx.latency.toFixed(0)}ms`, 0, 0, 0]];
    case 'CRASH':
      return [['E140', 'ERROR', 'Service unavailable', 'Health check failed, instance marked DOWN', 1, 0, 0],
              ['E141', 'ERROR', 'Connection refused', 'Connection refused: service not responding', 1, 0, 0]][randInt(0, 1)];
    case 'DEPLOY':
      return [['E150', 'ERROR', 'Unhandled exception', 'NullPointerException in handler after deployment v' + randInt(2, 9), 1, 1, 0]];
    case 'CONFIG':
      return [['E160', 'ERROR', 'Configuration error', "Invalid configuration value for key 'timeout_ms', using default", 1, 0, 0]];
    default:
      return [];
  }
}
function downstreamTemplates(root, ctx) {
  return ctx.intensity > 0.5
    ? [['E201', 'ERROR', 'Upstream timeout', `Timed out waiting for upstream service ${root}`, 1, 0, 1]]
    : [['E200', 'WARN', 'Upstream dependency slow', `Upstream service ${root} responded slowly (${ctx.latency.toFixed(0)}ms)`, 0, 0, 0]];
}

// ---------- accumulators ----------
const metricsRows = [];
const logsRows = [];
const tracesRows = [];
const depRows = [];
const multiRows = [];
const labelRows = [];

let traceCounter = 0;

for (let ci = 0; ci < NUM_CASES; ci++) {
  const caseId = `RE2-OB-${String(ci + 1).padStart(3, '0')}`;
  const fault = FAULTS[ci % FAULTS.length];
  const root = choice(ROOT_CANDIDATES);
  const injectIdx = randInt(6, 14);
  const ramp = 2;
  const peakDur = randInt(6, 12);
  const recovers = rand() < 0.6;
  const decline = recovers ? 3 : 0;
  const caseStart = new Date(BASE_DATE.getTime() + ci * 50 * 60000);
  const injectTime = fmtTime(new Date(caseStart.getTime() + injectIdx * 60000));

  function intensityAt(t) {
    if (t < injectIdx) return 0;
    if (t < injectIdx + ramp) return (t - injectIdx) / ramp;
    if (t < injectIdx + ramp + peakDur) return 1;
    if (decline > 0 && t < injectIdx + ramp + peakDur + decline) {
      return 1 - (t - (injectIdx + ramp + peakDur)) / decline;
    }
    return decline > 0 ? 0 : 1;
  }

  const downstreamEntries = DOWNSTREAM_MAP[root] || [];
  const downstreamLag = {};
  downstreamEntries.forEach((e) => (downstreamLag[e.s] = e.lag));

  // per-service AR(1) noise state
  const noiseState = {};
  SERVICES.forEach((s) => (noiseState[s] = { cpu: 0, memory: 0, latency: 0, error: 0 }));

  // series storage: metricsLookup[service][metric][t] = value
  const metricsLookup = {};
  SERVICES.forEach((s) => (metricsLookup[s] = { cpu: [], memory: [], latency: [], error_rate: [] }));

  const logsAgg = {}; // logsAgg[service][t] = {log_count,error_count,exception_count,timeout_count}
  SERVICES.forEach((s) => { logsAgg[s] = []; for (let t = 0; t < WINDOW; t++) logsAgg[s].push({ log_count: 0, error_count: 0, exception_count: 0, timeout_count: 0 }); });

  const traceAgg = {}; // traceAgg[service][t] = {count,errCount,sumDur,maxDur}
  SERVICES.forEach((s) => { traceAgg[s] = []; for (let t = 0; t < WINDOW; t++) traceAgg[s].push({ count: 0, errCount: 0, sumDur: 0, maxDur: 0 }); });

  const edgeAgg = {}; // edgeAgg[src>dst][t] = {count,errCount,sumDur,maxDur,timeoutCount}
  EDGES.forEach(([src, dst]) => {
    const key = `${src}>${dst}`;
    edgeAgg[key] = [];
    for (let t = 0; t < WINDOW; t++) edgeAgg[key].push({ count: 0, errCount: 0, sumDur: 0, maxDur: 0, timeoutCount: 0 });
  });

  // ---- metrics + logs generation ----
  for (let t = 0; t < WINDOW; t++) {
    const ts = fmtTime(new Date(caseStart.getTime() + t * 60000));
    for (const service of SERVICES) {
      const b = BASELINES[service];
      const isRoot = service === root;
      const lag = downstreamLag[service];
      let intensity = 0;
      let role = null;
      if (isRoot) { intensity = intensityAt(t); role = 'root'; }
      else if (lag !== undefined) { intensity = intensityAt(t - lag) * Math.pow(0.75, lag); role = 'downstream'; }

      // AR(1) smoothed noise per metric
      ['cpu', 'memory', 'latency', 'error'].forEach((m) => {
        const spread = (b[m][1] - b[m][0]) / 4;
        const fresh = randRange(-spread, spread);
        noiseState[service][m] = noiseState[service][m] * 0.5 + fresh * 0.5;
      });
      const center = {
        cpu: (b.cpu[0] + b.cpu[1]) / 2,
        memory: (b.memory[0] + b.memory[1]) / 2,
        latency: (b.latency[0] + b.latency[1]) / 2,
        error: (b.error[0] + b.error[1]) / 2,
      };

      let cpu = center.cpu + noiseState[service].cpu;
      let memory = center.memory + noiseState[service].memory;
      let latency = center.latency + noiseState[service].latency;
      let error_rate = Math.max(0, center.error + noiseState[service].error);

      if (intensity > 0) {
        const amp = fault.amp;
        if (role === 'root') {
          cpu += amp.cpu * intensity;
          memory += amp.memory * intensity;
          latency *= 1 + (amp.latencyMult - 1) * intensity;
          error_rate += amp.errorAdd * intensity;
        } else {
          cpu += amp.cpu * 0.15 * intensity;
          memory += amp.memory * 0.1 * intensity;
          latency *= 1 + (amp.latencyMult - 1) * 0.5 * intensity;
          error_rate += amp.errorAdd * 0.5 * intensity;
        }
      }
      cpu = clamp(cpu, 0, 100);
      memory = clamp(memory, 0, 100);
      latency = clamp(latency, 5, 20000);
      error_rate = clamp(error_rate, 0, 100);

      metricsLookup[service].cpu.push(cpu);
      metricsLookup[service].memory.push(memory);
      metricsLookup[service].latency.push(latency);
      metricsLookup[service].error_rate.push(error_rate);

      // emit metric rows (long format)
      [['cpu', cpu, 100], ['memory', memory, 100], ['latency', latency, 1000], ['error_rate', error_rate, 100]].forEach(([metricName, value, normDiv]) => {
        const series = metricName === 'cpu' ? metricsLookup[service].cpu : metricName === 'memory' ? metricsLookup[service].memory : metricName === 'latency' ? metricsLookup[service].latency : metricsLookup[service].error_rate;
        const windowStart = Math.max(0, series.length - 5);
        const win = series.slice(windowStart);
        const mean = win.reduce((a, b2) => a + b2, 0) / win.length;
        const variance = win.reduce((a, b2) => a + (b2 - mean) ** 2, 0) / win.length;
        const std = Math.sqrt(variance);
        const prev = series.length > 1 ? series[series.length - 2] : value;
        const rateOfChange = value - prev;
        const normalized = Math.min(1, value / normDiv);
        metricsRows.push([caseId, ts, service, metricName, value.toFixed(2), normalized.toFixed(4), mean.toFixed(2), std.toFixed(2), rateOfChange.toFixed(2)]);
      });

      // logs
      const ctx = { cpu, memory, latency, error_rate, intensity };
      const la = logsAgg[service][t];
      const baseProb = 0.12 + intensity * 0.75;
      if (rand() < baseProb && intensity > 0) {
        const templates = role === 'root' ? rootTemplates(fault, ctx) : downstreamTemplates(root, ctx);
        const nLogs = intensity > 0.5 ? randInt(1, 2) : 1;
        for (let k = 0; k < Math.min(nLogs, templates.length || 1); k++) {
          const tpl = templates[k % templates.length];
          if (!tpl) continue;
          const [eventId, level, template, message, isErr, isExc, isTo] = tpl;
          const eventCount = randInt(1, 5 + Math.round(intensity * 35));
          logsRows.push([caseId, ts, service, level, eventId, template, message, isErr, isExc, isTo, eventCount]);
          la.log_count += 1; la.error_count += isErr; la.exception_count += isExc; la.timeout_count += isTo;
        }
      } else if (rand() < 0.1) {
        logsRows.push([caseId, ts, service, 'INFO', 'E001', 'Request processed', 'Request handled successfully', 0, 0, 0, randInt(50, 200)]);
        la.log_count += 1;
      }
    }

    // ---- traces for this minute ----
    const numRequests = randInt(2, 5);
    for (let r = 0; r < numRequests; r++) {
      traceCounter += 1;
      const traceId = `T${traceCounter}`;
      const spanIds = {};
      EDGES.forEach(([src, dst, endpoint, baseLatency], idx) => {
        const spanId = `${traceId}-S${idx}`;
        let parentSpanId = '';
        if (src === 'frontend') parentSpanId = '';
        else if (src === 'api_gateway') parentSpanId = spanIds['frontend>api_gateway'];
        else if (src === 'order') parentSpanId = spanIds['api_gateway>order'];
        else if (src === 'payment' || src === 'inventory') parentSpanId = spanIds[`order>${src}`];
        spanIds[`${src}>${dst}`] = spanId;

        const destLatencySeries = metricsLookup[dst].latency;
        const destErrorSeries = metricsLookup[dst].error_rate;
        const destLatencyNow = destLatencySeries[t];
        const destErrorNow = destErrorSeries[t];
        const jitter = randRange(0.85, 1.15);
        const duration = Math.round(destLatencyNow * jitter);
        const isTimeout = duration > baseLatency * 6;
        const isErrorRoll = rand() * 100 < destErrorNow;
        const isError = isTimeout || isErrorRoll;
        const status = isError ? 'ERROR' : 'OK';
        const httpStatus = isTimeout ? 504 : isError ? 500 : 200;

        tracesRows.push([caseId, ts, traceId, spanId, parentSpanId, src, dst, endpoint, duration, status, isError ? 1 : 0, httpStatus, endpoint, `retry=${isTimeout ? 1 : 0}`]);

        const key = `${src}>${dst}`;
        const ea = edgeAgg[key][t];
        ea.count += 1; ea.errCount += isError ? 1 : 0; ea.sumDur += duration; ea.maxDur = Math.max(ea.maxDur, duration); ea.timeoutCount += isTimeout ? 1 : 0;

        const ta = traceAgg[dst][t];
        ta.count += 1; ta.errCount += isError ? 1 : 0; ta.sumDur += duration; ta.maxDur = Math.max(ta.maxDur, duration);
      });
    }
  }

  // ---- flush dependency_edges ----
  for (let t = 0; t < WINDOW; t++) {
    const ts = fmtTime(new Date(caseStart.getTime() + t * 60000));
    EDGES.forEach(([src, dst]) => {
      const key = `${src}>${dst}`;
      const ea = edgeAgg[key][t];
      const meanLatency = ea.count ? ea.sumDur / ea.count : 0;
      const errorRatio = ea.count ? ea.errCount / ea.count : 0;
      const latencyRatio = Math.min(1, meanLatency / 1000);
      const edgeWeight = clamp(0.6 * errorRatio + 0.4 * latencyRatio, 0, 1);
      depRows.push([caseId, ts, src, dst, ea.count, meanLatency.toFixed(2), ea.maxDur, ea.errCount, ea.timeoutCount, edgeWeight.toFixed(2)]);
    });
  }

  // ---- flush multimodal_features ----
  const inboundEdgesByDest = {};
  EDGES.forEach(([src, dst]) => { (inboundEdgesByDest[dst] = inboundEdgesByDest[dst] || []).push(src); });

  for (let t = 0; t < WINDOW; t++) {
    const ts = fmtTime(new Date(caseStart.getTime() + t * 60000));
    for (const service of SERVICES) {
      const cpu = metricsLookup[service].cpu[t];
      const memory = metricsLookup[service].memory[t];
      const latency = metricsLookup[service].latency[t];
      const errorRate = metricsLookup[service].error_rate[t];
      const la = logsAgg[service][t];
      const ta = traceAgg[service][t];
      const meanTraceLatency = ta.count ? ta.sumDur / ta.count : 0;

      const inbound = inboundEdgesByDest[service] || [];
      let depLatSum = 0, depLatCount = 0;
      inbound.forEach((src) => {
        const ea = edgeAgg[`${src}>${service}`][t];
        if (ea.count) { depLatSum += ea.sumDur / ea.count; depLatCount += 1; }
      });
      const dependencyLatency = depLatCount ? depLatSum / depLatCount : 0;

      multiRows.push([
        caseId, ts, service,
        cpu.toFixed(2), memory.toFixed(2), latency.toFixed(2), errorRate.toFixed(2),
        la.log_count, la.error_count, la.exception_count, la.timeout_count,
        ta.count, ta.errCount, meanTraceLatency.toFixed(2), ta.maxDur,
        inbound.length, dependencyLatency.toFixed(2),
      ]);
    }
  }

  labelRows.push([caseId, fault.name, root, fault.indicator, injectTime]);
}

// ---------- CSV writer ----------
function csvEscape(v) {
  const s = String(v);
  if (/[",\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}
function writeCsv(filename, header, rows) {
  const lines = [header.join(',')];
  for (const row of rows) lines.push(row.map(csvEscape).join(','));
  fs.writeFileSync(path.join(OUT_DIR, filename), lines.join('\n') + '\n', 'utf-8');
  console.log(filename, rows.length, 'rows');
}

writeCsv('metrics_processed.csv',
  ['case_id', 'time', 'service', 'metric_name', 'value', 'normalized_value', 'rolling_mean', 'rolling_std', 'rate_of_change'],
  metricsRows);

writeCsv('logs_processed.csv',
  ['case_id', 'time', 'service', 'log_level', 'event_id', 'log_template', 'message', 'is_error', 'is_exception', 'is_timeout', 'event_count'],
  logsRows);

writeCsv('traces_processed.csv',
  ['case_id', 'time', 'trace_id', 'span_id', 'parent_span_id', 'source_service', 'destination_service', 'operation', 'duration', 'status', 'error', 'http_status', 'endpoint', 'attributes'],
  tracesRows);

writeCsv('dependency_edges.csv',
  ['case_id', 'time_window', 'source_service', 'destination_service', 'request_count', 'mean_latency', 'max_latency', 'error_count', 'timeout_count', 'edge_weight'],
  depRows);

writeCsv('multimodal_features.csv',
  ['case_id', 'time', 'service', 'cpu', 'memory', 'latency', 'error_rate', 'log_count', 'error_count', 'exception_count', 'timeout_count', 'trace_request_count', 'trace_error_count', 'mean_trace_latency', 'max_trace_latency', 'dependency_count', 'dependency_latency'],
  multiRows);

writeCsv('labels.csv',
  ['case_id', 'fault_type', 'root_cause_service', 'root_cause_indicator', 'inject_time'],
  labelRows);

console.log('\nDone. Cases:', NUM_CASES, 'Window per case:', WINDOW, 'minutes');
