export type FleetPoint = {
  latitude: number;
  longitude: number;
};

export type DriverLocation = FleetPoint & {
  accuracy: number | null;
  timestamp: number;
  heading?: number | null;
  speed?: number | null;
  route_version: number;
  source: "GPS" | "MANUAL";
};

export type FleetDriver = {
  id: string;
  name: string;
  vehicle_id: string;
  vehicle_type: string;
  payload_kg: number;
  carry_kg: number;
  max_packages: number;
  max_walk_m: number;
  available: boolean;
  color: string;
  operational_status: string;
  phase: string;
  route_version: number;
  revision: number;
  started_at: number | null;
  ended_at: number | null;
  parked_bay_id: string | null;
  previous_bay_id: string | null;
  current_visit_id: string | null;
  error_message: string;
  dropped_out: boolean;
  handoff_confirmed: boolean;
  connected: boolean;
  last_contact_at: number | null;
  invitation: { id: string; expires_at: number } | null;
  gps_status: string;
  location: DriverLocation | null;
  assigned_count: number;
  completed_count: number;
  failed_count: number;
  pending_count: number;
  earned_paise: number;
  daily_earned_paise: number;
  remaining_paise: number;
  max_achievable_paise: number;
  original_projected_paise: number;
};

export type FleetDelivery = {
  delivery_id: string;
  label: string;
  latitude: number;
  longitude: number;
  package_count: number;
  weight_kg: number;
  service_seconds: number;
  instructions: string;
  priority: number;
  deadline_epoch: number | null;
  status: string;
  assigned_driver_id: string | null;
  original_driver_id: string | null;
  assigned_bay_id: string | null;
  visit_id: string | null;
  sequence_index: number | null;
  estimated_arrival: number | null;
  completed_at: number | null;
  failure_reason: string | null;
  unassigned_reason: string | null;
  earnings_paise: number;
};

export type FleetBay = {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  capacity: number;
  access: string;
  permitted: boolean;
  restricted_vehicle: string;
  opens: number;
  closes: number;
  max_minutes: number;
  search_seconds: number;
  failure_seconds: number;
  status: "AVAILABLE_REPORTED" | "OCCUPIED_REPORTED" | "CLOSED" | "UNKNOWN";
  condition: string;
  ttl_minutes: number;
  observed_at: number;
  reporter: string;
  busy_lanes: number;
  busy_until: number;
  is_fictional_demo: boolean;
  active_reservations_count: number;
  occupied_count: number;
  overrun_count: number;
};

export type FleetVisit = {
  id: string;
  driver_id: string;
  vehicle_id: string;
  bay_id: string;
  bay_name: string;
  visit_order: number;
  lane_index: number;
  stop_ids: string[];
  arrival_time: number;
  start_time: number;
  end_time: number;
  drive_seconds: number;
  drive_meters: number;
  search_seconds: number;
  wait_seconds: number;
  walk_seconds: number;
  walk_meters: number;
  service_seconds: number;
  disruption_seconds: number;
  total_cost_seconds: number;
  status: string;
  reason: string;
  legs: { meters: number; seconds: number }[];
  road_polyline: string;
  foot_polyline: string;
};

export type FleetReservation = {
  id: string;
  driver_id: string;
  vehicle_id: string;
  bay_id: string;
  visit_id: string;
  lane_index: number;
  estimated_arrival: number;
  reserved_start: number;
  reserved_end: number;
  status: string;
  revision: number;
  actual_arrival: number | null;
  actual_departure: number | null;
  overrun_flagged: boolean;
};

export type FleetEvent = {
  id: string;
  driver_id: string | null;
  vehicle_id: string | null;
  delivery_id: string | null;
  bay_id: string | null;
  kind: string;
  message: string;
  note: string;
  resolved: boolean;
  created_at: number;
};

export type FairnessMetrics = {
  eligible_driver_count: number;
  min_earnings_paise: number;
  max_earnings_paise: number;
  avg_earnings_paise: number;
  earnings_gap_paise: number;
  delivery_distribution: Record<string, number>;
  workload_distribution_seconds: Record<string, number>;
  earnings_per_hour_paise: Record<string, number>;
  jains_fairness_index: number | null;
  jains_status: string;
  explanation: string;
  reason_for_gap?: string;
};

export type DriverPlanPreview = {
  driver_id: string;
  driver_name: string;
  vehicle_id: string;
  color: string;
  assigned_deliveries: number;
  assigned_packages: number;
  vehicle_weight_kg: number;
  payload_kg: number;
  parking_visits: number;
  driving_meters: number;
  walking_meters: number;
  estimated_working_seconds: number;
  predicted_wait_seconds: number;
  expected_earnings_paise: number;
  warnings: string[];
  visits: {
    bay_id: string;
    bay_name: string;
    visit_order: number;
    lane_index: number;
    stop_ids: string[];
    arrival_time: number;
    start_time: number;
    end_time: number;
    drive_seconds: number;
    drive_meters: number;
    search_seconds: number;
    wait_seconds: number;
    walk_seconds: number;
    walk_meters: number;
    service_seconds: number;
    total_cost_seconds: number;
    weight_kg: number;
    package_count: number;
    reason: string;
  }[];
};

export type OptimizationResult = {
  strategy: "EFFICIENCY" | "BALANCED" | "FAIRNESS";
  solver_status: string;
  solver_ms: number;
  all_routes_validated?: boolean;
  telemetry?: {
    candidate_gen_ms: number;
    solver_ms: number;
    provider_ms: number;
    total_ms: number;
    refinement_rounds: number;
    routing_requests: number;
    matrix_elements: number;
    final_solver_status: string;
  };
  earning_rate_paise: number;
  served_count: number;
  unassigned_count: number;
  unassigned_deliveries: { delivery_id: string; reason: string }[];
  driver_plans: DriverPlanPreview[];
  metrics: {
    total_operational_time_seconds: number;
    elapsed_work_time_seconds: number;
    expected_disruption_penalty_seconds: number;
    fleet_completion_time_seconds: number;
    total_driving_seconds: number;
    total_parking_search_seconds: number;
    total_parking_wait_seconds: number;
    total_walking_seconds: number;
    total_service_seconds: number;
    total_driving_meters: number;
    total_walking_meters: number;
    efficiency_reference_cost_seconds: number;
    cost_vs_efficiency_pct: number;
  };
  fairness: FairnessMetrics;
  warnings: string[];
};

export type OptimizationPreviewResponse = {
  preview_id: string;
  expires_at: number;
  state_version: number;
  depot: { name: string; latitude: number; longitude: number };
  strategy: "EFFICIENCY" | "BALANCED" | "FAIRNESS";
  result: OptimizationResult;
  comparisons: Record<"EFFICIENCY" | "BALANCED" | "FAIRNESS", OptimizationResult> | null;
};

export type EarningsSummary = {
  label: string;
  rate_paise: number;
  settings_rate_paise: number;
  ist_date: string;
  total_earned_paise: number;
  daily_earned_paise: number;
  total_remaining_paise: number;
  total_max_achievable_paise: number;
  total_original_projected_paise: number;
  avg_earned_paise: number;
  highest_earned_paise: number;
  lowest_earned_paise: number;
  earnings_gap_paise: number;
  completed_count: number;
  failed_count: number;
  pending_count: number;
  by_driver: {
    driver_id: string;
    driver_name: string;
    vehicle_id: string;
    color: string;
    assigned: number;
    completed: number;
    failed: number;
    pending: number;
    earned_paise: number;
    remaining_paise: number;
    max_achievable_paise: number;
    original_projected_paise: number;
  }[];
  entries: {
    id: string;
    delivery_id: string;
    driver_id: string;
    vehicle_id: string;
    amount_paise: number;
    rate_paise: number;
    ist_date: string;
    created_at: number;
  }[];
  fairness_actual: FairnessMetrics;
};

export type FleetSnapshot = {
  state_version: number;
  route_version: number;
  updated_at: number;
  configured: boolean;
  public_demo: boolean;
  mobile: { enabled: boolean; origin: string | null };
  settings: {
    earning_rate_paise: number;
    depot_name: string;
    depot_lat: number;
    depot_lng: number;
    default_strategy: "EFFICIENCY" | "BALANCED" | "FAIRNESS";
    max_stops_per_dispatch: number;
  };
  dispatch: {
    id: string;
    name: string;
    status: string;
    strategy: "EFFICIENCY" | "BALANCED" | "FAIRNESS";
    depot_name: string;
    depot_lat: number;
    depot_lng: number;
    earning_rate_paise: number;
    created_at: number;
    confirmed_at: number | null;
    completed_at: number | null;
  };
  kpis: {
    registered_drivers: number;
    available_drivers: number;
    connected_drivers: number;
    drivers_on_shift: number;
    active_deliveries: number;
    completed_deliveries: number;
    failed_deliveries: number;
    pending_deliveries: number;
    active_reservations: number;
    occupied_bays: number;
    total_earned_paise: number;
    projected_remaining_paise: number;
    open_issues: number;
  };
  drivers: FleetDriver[];
  deliveries: FleetDelivery[];
  bays: FleetBay[];
  visits: FleetVisit[];
  reservations: FleetReservation[];
  earnings: EarningsSummary;
  optimization_summary: {
    strategy: string;
    solver_status: string;
    solver_ms: number;
    metrics: OptimizationResult["metrics"];
    fairness: FairnessMetrics;
    served_count: number;
    unassigned_count: number;
    confirmed_at: number;
  } | null;
  events: FleetEvent[];
  open_issues: FleetEvent[];
  setup_checklist: {
    depot_configured: boolean;
    drivers_ready: boolean;
    bays_ready: boolean;
    deliveries_ready: boolean;
    optimized: boolean;
    confirmed: boolean;
    paired: boolean;
  };
};

export function formatINR(paise: number): string {
  const rupees = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: paise % 100 === 0 ? 0 : 2,
  }).format(rupees);
}

export function formatISTTime(epoch: number | null | undefined): string {
  if (!epoch) return "—";
  return new Date(epoch * 1000).toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const mins = Math.floor(seconds / 60);
  const rem = Math.round(seconds % 60);
  return rem ? `${mins}m ${rem}s` : `${mins} min`;
}
