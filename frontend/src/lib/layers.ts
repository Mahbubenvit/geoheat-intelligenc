import {
  BarChart3,
  BrainCircuit,
  EyeOff,
  FileText,
  Flame,
  Globe2,
  Leaf,
  type LucideIcon,
  PieChart,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sprout,
  Users,
} from "lucide-react";

export type MapLayerId = "uhvi" | "driver" | "stability" | "heat" | "vegetation" | "population" | "none";

export interface LayerInfo {
  id: MapLayerId;
  label: string;
  /** Short name for the layer bar. */
  short: string;
  icon: LucideIcon;
  description: string;
}

export const LAYERS: LayerInfo[] = [
  { id: "uhvi", short: "Vulnerability", icon: ShieldAlert, label: "Heat vulnerability (UHVI)", description: "Composite index, 5 classes" },
  { id: "driver", short: "Main driver", icon: PieChart, label: "Main driver", description: "Component contributing most to each cell's UHVI" },
  { id: "stability", short: "Robustness", icon: ShieldCheck, label: "Class robustness", description: "How often a cell keeps its class when weights vary" },
  { id: "heat", short: "Heat", icon: Flame, label: "Heat exposure (H)", description: "UHVI heat component, 0–100" },
  { id: "vegetation", short: "Vegetation", icon: Leaf, label: "Lack of vegetation (G)", description: "UHVI vegetation component, 0–100" },
  { id: "population", short: "Population", icon: Users, label: "Population density", description: "People per km² (gridded)" },
  { id: "none", short: "None", icon: EyeOff, label: "None", description: "Base map and cities only" },
];

/** Modules whose workspace is a chart dashboard for the selected city (Map | Dashboard switch). */
export const DASHBOARD_MODULES: ModuleId[] = ["explorer", "heat", "population", "vegetation", "vulnerability", "planner"];

export type ModuleId =
  | "explorer" | "heat" | "population" | "vegetation" | "vulnerability"
  | "ai" | "planner" | "comparison" | "reports" | "settings";

export interface ModuleInfo {
  id: ModuleId;
  label: string;
  icon: LucideIcon;
  /** Map layer shown when the module is opened (modules that analyse a map layer). */
  layer?: MapLayerId;
  /** Stage in which the module's own workspace is built (shown honestly in the UI). */
  plannedStage?: number;
  plannedSummary?: string;
}

export const MODULES: ModuleInfo[] = [
  { id: "explorer", label: "Global Explorer", icon: Globe2, layer: "uhvi" },
  { id: "heat", label: "Heat Analysis", icon: Flame, layer: "heat" },
  { id: "population", label: "Population Exposure", icon: Users, layer: "population" },
  { id: "vegetation", label: "Vegetation Analysis", icon: Leaf, layer: "vegetation" },
  { id: "vulnerability", label: "Vulnerability Index", icon: ShieldAlert, layer: "uhvi" },
  { id: "ai", label: "AI Temperature Model", icon: BrainCircuit },
  { id: "planner", label: "Climate Action Planner", icon: Sprout, layer: "uhvi" },
  { id: "comparison", label: "City Comparison", icon: BarChart3 },
  { id: "reports", label: "Reports and Exports", icon: FileText },
  { id: "settings", label: "Index Settings", icon: Settings },
];
