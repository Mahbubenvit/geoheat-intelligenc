import { AlertTriangle, BrainCircuit, Loader2 } from "lucide-react";
import { useMemo, useState, type PointerEvent } from "react";

import { useAiModel } from "../api/hooks";
import type { LstModelReport } from "../api/types";
import { fmtDate, fmtNumber } from "../lib/format";
import ChartCard from "./charts/ChartCard";

type Cell = LstModelReport["cells"][number];

/** One hue, light → dark, for temperature. */
const TEMP_RAMP = ["#fee6ce", "#fdd0a2", "#fdae6b", "#fd8d3c", "#f16913", "#d94801", "#a63603", "#7f2704"];
/** Diverging: blue (predicted too cool) – grey – red (predicted too warm), in °C. */
const ERROR_RAMP = ["#104281", "#2a78d6", "#9ec5f4", "#e4e3df", "#f4aaa9", "#e34948", "#8f2423"];
const ERROR_BREAKS = [-3, -2, -1, 1, 2, 3];
const ERROR_LABELS = ["< −3", "−3 to −2", "−2 to −1", "within 1", "1 to 2", "2 to 3", "> 3"];

const errorColor = (d: number) => ERROR_RAMP[ERROR_BREAKS.filter((b) => d >= b).length]!;

function CellMap({ title, cells, color, onHover }: {
  title: string; cells: Cell[]; color: (c: Cell) => string; onHover: (c: Cell | null) => void;
}) {
  const { paths, width, height, index } = useMemo(() => {
    const width = Math.max(...cells.map((c) => c[0])) + 1;
    const height = Math.max(...cells.map((c) => c[1])) + 1;
    const byColor = new Map<string, string>();
    const index = new Map<string, Cell>();
    for (const c of cells) {
      const fill = color(c);
      byColor.set(fill, `${byColor.get(fill) ?? ""}M${c[0]} ${height - 1 - c[1]}h1v1h-1z`);
      index.set(`${c[0]},${height - 1 - c[1]}`, c);
    }
    return { paths: [...byColor], width, height, index };
  }, [cells, color]);

  const move = (e: PointerEvent<SVGSVGElement>) => {
    const matrix = e.currentTarget.getScreenCTM?.();
    if (!matrix) return;
    const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse());
    onHover(index.get(`${Math.floor(p.x)},${Math.floor(p.y)}`) ?? null);
  };

  return (
    <figure className="min-w-0">
      <figcaption className="mb-1 text-xs font-medium text-slate-700">{title}</figcaption>
      <svg role="img" aria-label={`Map: ${title}`} viewBox={`0 0 ${width} ${height}`} className="h-56 w-full"
        shapeRendering="crispEdges" onPointerMove={move} onPointerLeave={() => onHover(null)}>
        {paths.map(([fill, d]) => <path key={fill} d={d} fill={fill} />)}
      </svg>
    </figure>
  );
}

function Legend({ colors, from, to }: { colors: string[]; from: string; to: string }) {
  return (
    <div className="flex items-center gap-2 text-[11px] text-slate-600">
      <span>{from}</span>
      <span className="flex" aria-hidden>{colors.map((c) => <span key={c} className="h-3 w-5" style={{ background: c }} />)}</span>
      <span>{to}</span>
    </div>
  );
}

function Maps({ report }: { report: LstModelReport }) {
  const [hover, setHover] = useState<Cell | null>(null);
  const { tempColor, errColor, low, high, errorRows } = useMemo(() => {
    const observed = report.cells.map((c) => c[2]).sort((a, b) => a - b);
    // 2nd–98th percentile, so a few extreme cells don't flatten the scale.
    const low = observed[Math.floor(observed.length * 0.02)] ?? 0;
    const high = observed[Math.floor(observed.length * 0.98)] ?? 1;
    const ramp = (v: number) =>
      TEMP_RAMP[Math.max(0, Math.min(TEMP_RAMP.length - 1, Math.floor(((v - low) / (high - low || 1)) * TEMP_RAMP.length)))]!;
    const counts = ERROR_RAMP.map((colour) => report.cells.filter((c) => errorColor(c[3] - c[2]) === colour).length);
    return {
      low, high,
      tempColor: { observed: (c: Cell) => ramp(c[2]), predicted: (c: Cell) => ramp(c[3]) },
      errColor: (c: Cell) => errorColor(c[3] - c[2]),
      errorRows: ERROR_LABELS.map((label, i) => [label, counts[i]!]),
    };
  }, [report]);

  return (
    <ChartCard title="Where the model is right and wrong" className="xl:col-span-2"
      takeaway="Each prediction comes from a model that did not train on that part of the city."
      footnote={`Cells of ${fmtNumber(report.cell_m)} m, north at the top. Blank cells lack at least one input. The temperature scale covers the middle 96 % of cells.`}
      table={{ columns: ["Prediction error (°C)", "Cells"], rows: errorRows }}>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <CellMap title="Measured by satellite" cells={report.cells} color={tempColor.observed} onHover={setHover} />
        <CellMap title="Predicted by the model" cells={report.cells} color={tempColor.predicted} onHover={setHover} />
        <CellMap title="Prediction error" cells={report.cells} color={errColor} onHover={setHover} />
      </div>
      <div className="mt-2 flex flex-wrap justify-between gap-2">
        <Legend colors={TEMP_RAMP} from={`${fmtNumber(low, 0)} °C`} to={`${fmtNumber(high, 0)} °C`} />
        <Legend colors={ERROR_RAMP} from="Too cool by > 3 °C" to="Too warm by > 3 °C" />
      </div>
      <p className="mt-1 h-4 text-xs tabular-nums text-slate-700" aria-live="polite">
        {hover ? `Measured ${fmtNumber(hover[2], 1)} °C · predicted ${fmtNumber(hover[3], 1)} °C` : "Point at a cell to read its values."}
      </p>
    </ChartCard>
  );
}

function Report({ report }: { report: LstModelReport }) {
  const chosen = report.models.find((m) => m.name === report.chosen_model)!;
  const linear = report.models.find((m) => m.name === "Linear regression, with surroundings");
  const top = report.importance[0]!;
  const largest = Math.max(top.r2_drop, 0.001);
  const tiles = [
    ["Variation explained (R²)", fmtNumber(chosen.r2, 2), "1 is perfect, 0 is guessing the average"],
    ["Typical error", `${fmtNumber(chosen.mae_c, 1)} °C`, `Temperatures vary by about ${fmtNumber(report.lst_sd_c, 1)} °C (sd)`],
    ["Grid cells", fmtNumber(report.cells_used), `of ${fmtNumber(report.cells_total)} had every input`],
  ];

  return (
    <>
      {report.outdated && (
        <p role="status" className="mb-3 flex items-center gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <AlertTriangle className="h-4 w-4 shrink-0" /> The city has been re-analysed since this model was trained. Train it again.
        </p>
      )}
      <div className="mb-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
        {tiles.map(([label, value, sub]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-white p-3">
            <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
            <div className="text-2xl font-semibold text-slate-900">{value}</div>
            <div className="text-xs text-slate-500">{sub}</div>
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <Maps report={report} />
        <ChartCard title="What influences the predictions"
          takeaway={<>{top.label} matters most to this model.</>}
          footnote="Loss in R² on unseen blocks when one input is shuffled. Related inputs share influence, and influence is not proof of cause.">
          <ul className="space-y-1.5">
            {report.importance.map((f) => (
              <li key={f.feature} className="grid grid-cols-[11rem_1fr_3rem] items-center gap-2 text-xs">
                <span className="text-slate-700">{f.label}</span>
                <span className="h-3"><span className="block h-3 rounded-r" style={{ width: `${(Math.max(f.r2_drop, 0) / largest) * 100}%`, background: "#2a78d6" }} /></span>
                <span className="text-right tabular-nums text-slate-900">{fmtNumber(f.r2_drop, 2)}</span>
              </li>
            ))}
          </ul>
        </ChartCard>
        <ChartCard title="Is the AI better than simpler methods?"
          takeaway={linear ? <>The random forest explains {fmtNumber(chosen.r2, 2)} of the variation, linear regression {fmtNumber(linear.r2, 2)}.</> : undefined}
          footnote={`All tested on whole ${fmtNumber(report.block_km)} km blocks left out of training (${report.folds} rounds).`}>
          <table className="w-full text-left text-xs tabular-nums">
            <thead className="text-slate-500">
              <tr><th className="py-1 font-medium">Method</th><th className="font-medium">R²</th><th className="font-medium">Typical error</th></tr>
            </thead>
            <tbody className="text-slate-800">
              {report.models.map((m) => (
                <tr key={m.name} className={`border-t border-slate-100 ${m.name === report.chosen_model ? "font-semibold" : ""}`}>
                  <td className="py-1 pr-2">{m.name}</td><td className="pr-2">{fmtNumber(m.r2, 2)}</td><td>{fmtNumber(m.mae_c, 2)} °C</td>
                </tr>
              ))}
            </tbody>
          </table>
        </ChartCard>
      </div>
      <ul className="mt-3 space-y-0.5 text-[11px] text-slate-500">
        <li>• It estimates surface temperature (not air temperature) from vegetation, built-up share and population. It does not forecast.</li>
        <li>• An association is not proof that changing an input would change the temperature by a given amount.</li>
        <li>• The satellite temperature product itself uses vegetation information, which may strengthen the vegetation link.</li>
        <li>• Trained and tested within this city only, on the analysis run of {fmtDate(report.run_date)}.</li>
      </ul>
    </>
  );
}

/** The surface-temperature model of one city: accuracy, influences and error maps. */
export default function AiModel({ cityId, cityName }: { cityId: number | null; cityName?: string }) {
  const q = useAiModel(cityId);
  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="AI temperature model">
      <h2 className="mb-1 flex items-center gap-2 text-base font-semibold text-slate-900">
        <BrainCircuit className="h-5 w-5 text-orange-500" aria-hidden /> AI temperature model{cityName ? ` · ${cityName}` : ""}
      </h2>
      <p className="mb-3 text-sm text-slate-600">
        A machine-learning model (random forest) estimates daytime surface temperature from vegetation, built-up share and population.
      </p>
      {cityId === null ? <p className="text-sm text-slate-500">Search for a city to see its model.</p>
        : q.isLoading ? <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />Loading model…</p>
        : q.error ? <p role="alert" className="text-sm text-red-700">Could not load the model: {q.error.message}</p>
        : q.data ? <Report report={q.data} />
        : (
          <p className="rounded-lg bg-white p-3 text-sm text-slate-600">
            No model has been trained for this city. After its heat analysis, run{" "}
            <code className="rounded bg-slate-100 px-1">python -m scripts.train_lst_model --city &lt;CITY-CODE&gt;</code> in <code className="rounded bg-slate-100 px-1">backend/</code>.
          </p>
        )}
    </div>
  );
}
