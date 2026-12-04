import { Table2 } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

export interface DataTable {
  columns: string[];
  rows: (string | number)[][];
}

interface Props {
  title: string;
  /** One-sentence takeaway shown under the title – the chart's point in words. */
  takeaway?: ReactNode;
  children: ReactNode;
  footnote?: ReactNode;
  table?: DataTable;
  className?: string;
}

/** A chart with its title, takeaway, optional footnote and an accessible data-table view. */
export default function ChartCard({ title, takeaway, children, footnote, table, className = "" }: Props) {
  const [showTable, setShowTable] = useState(false);
  const id = useId();
  return (
    <section className={`flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-3 ${className}`} aria-labelledby={id}>
      <div className="mb-1 flex items-start justify-between gap-2">
        <h3 id={id} className="text-sm font-semibold text-slate-800">{title}</h3>
        {table && (
          <button type="button" onClick={() => setShowTable((v) => !v)} aria-pressed={showTable}
            className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-slate-500 hover:bg-slate-100"
            title={showTable ? "Show chart" : "Show data table"}>
            <Table2 className="h-3.5 w-3.5" aria-hidden /> {showTable ? "Chart" : "Table"}
          </button>
        )}
      </div>
      {takeaway && <p className="mb-2 text-xs text-slate-600">{takeaway}</p>}
      {showTable && table ? (
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-left text-xs tabular-nums">
            <thead className="sticky top-0 bg-white text-slate-500">
              <tr>{table.columns.map((c) => <th key={c} className="py-1 pr-3 font-medium">{c}</th>)}</tr>
            </thead>
            <tbody className="text-slate-800">
              {table.rows.map((r, i) => (
                <tr key={i} className="border-t border-slate-100">
                  {r.map((v, j) => <td key={j} className="py-0.5 pr-3">{v}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="min-h-0 flex-1">{children}</div>
      )}
      {footnote && <p className="mt-1.5 text-[10px] leading-snug text-slate-500">{footnote}</p>}
    </section>
  );
}

export function EmptyChart({ children }: { children: ReactNode }) {
  return <div className="flex h-40 items-center justify-center rounded-lg bg-slate-50 px-4 text-center text-xs text-slate-400">{children}</div>;
}
