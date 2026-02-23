source("analysis/helpers/load_data.R")

library(tidyverse)

# --- Load data ---
grid <- hourly |>
  transmute(
    hour_bucket,
    year_month = format(hour_bucket, "%Y-%m"),
    grid_import_w = pmax(0, avg_power),
    grid_export_w = pmax(0, -avg_power)
  )

pv_raw <- load_stats_sensor(PV_SENSOR) |>
  transmute(
    hour_bucket,
    pv_w = pmax(0, avg)
  )

hp_heat <- load_stats_sensor(HP_HEAT_POWER) |>
  transmute(hour_bucket, hp_heat_w = pmax(0, avg))

hp_dhw <- load_stats_sensor(HP_DHW_POWER) |>
  transmute(hour_bucket, hp_dhw_w = pmax(0, avg))

hp_total <- load_stats_sensor(HP_CONSUMPTION) |>
  transmute(hour_bucket, hp_consumption_w = pmax(0, avg))

# --- Join all sources hourly ---
energy <- grid |>
  left_join(pv_raw, by = "hour_bucket") |>
  left_join(hp_heat, by = "hour_bucket") |>
  left_join(hp_dhw, by = "hour_bucket") |>
  left_join(hp_total, by = "hour_bucket") |>
  replace_na(list(pv_w = 0, hp_heat_w = 0, hp_dhw_w = 0, hp_consumption_w = 0)) |>
  mutate(
    # Total consumption = what we actually used (grid import + PV self-consumed)
    # PV self-consumed = PV produced - what got exported
    pv_self_consumed_w = pmax(0, pv_w - grid_export_w),
    total_consumption_w = grid_import_w + pv_self_consumed_w,
    # Consumption breakdown
    other_w = pmax(0, total_consumption_w - hp_heat_w - hp_dhw_w)
  )

# --- Monthly aggregation (W hours -> kWh) ---
monthly <- energy |>
  group_by(year_month) |>
  summarise(
    pv_production = sum(pv_w) / 1000,
    grid_import = sum(grid_import_w) / 1000,
    grid_export = sum(grid_export_w) / 1000,
    pv_self_consumed = sum(pv_self_consumed_w) / 1000,
    total_consumption = sum(total_consumption_w) / 1000,
    hp_heating = sum(hp_heat_w) / 1000,
    hp_dhw = sum(hp_dhw_w) / 1000,
    other = sum(other_w) / 1000,
    .groups = "drop"
  ) |>
  mutate(
    net_grid = grid_import - grid_export,
    self_sufficiency = ifelse(total_consumption > 0,
                              pv_self_consumed / total_consumption * 100, 0)
  )

# --- Console output ---
cat("\n=== Monthly Energy Balance (kWh) ===\n\n")
monthly |>
  mutate(across(where(is.numeric), \(x) round(x, 1))) |>
  print(n = Inf, width = Inf)

cat("\n=== Summary ===\n")
cat(sprintf("Total PV production:   %6.0f kWh\n", sum(monthly$pv_production)))
cat(sprintf("Total grid import:     %6.0f kWh\n", sum(monthly$grid_import)))
cat(sprintf("Total grid export:     %6.0f kWh\n", sum(monthly$grid_export)))
cat(sprintf("Total consumption:     %6.0f kWh\n", sum(monthly$total_consumption)))
cat(sprintf("Overall self-sufficiency: %.1f%%\n",
            sum(monthly$pv_self_consumed) / sum(monthly$total_consumption) * 100))

# ============================================================
# Chart 1: Monthly stacked bars — Supply vs Consumption
# ============================================================

supply_df <- monthly |>
  select(year_month, `PV self-consumed` = pv_self_consumed, `Grid import` = grid_import) |>
  pivot_longer(-year_month, names_to = "category", values_to = "kwh") |>
  mutate(side = "Supply")

consumption_df <- monthly |>
  select(year_month, `HP heating` = hp_heating, `HP DHW` = hp_dhw, `Other` = other) |>
  pivot_longer(-year_month, names_to = "category", values_to = "kwh") |>
  mutate(side = "Consumption")

balance_long <- bind_rows(supply_df, consumption_df) |>
  mutate(
    category = factor(category, levels = c(
      "Grid import", "PV self-consumed",
      "HP heating", "HP DHW", "Other"
    )),
    side = factor(side, levels = c("Supply", "Consumption"))
  )

palette_balance <- c(
  "Grid import"      = COLORS$import,
  "PV self-consumed" = COLORS$pv,
  "HP heating"       = COLORS$heat_pump,
  "HP DHW"           = COLORS$discharge,
  "Other"            = COLORS$muted
)

p1 <- ggplot(balance_long, aes(x = year_month, y = kwh, fill = category)) +
  geom_col(position = "stack") +
  facet_wrap(~side) +
  scale_fill_manual(values = palette_balance) +
  labs(
    title = "Monthly Energy Balance",
    subtitle = "Supply sources vs consumption breakdown",
    x = NULL,
    y = "Energy (kWh)",
    fill = NULL
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1, size = 8))

save_plot(p1, "51_energy_balance.png", width = 12, height = 7)

# ============================================================
# Chart 2: Self-sufficiency trend
# ============================================================

p2 <- ggplot(monthly, aes(x = year_month, y = self_sufficiency, group = 1)) +
  geom_line(color = COLORS$pv, linewidth = 1) +
  geom_point(color = COLORS$pv, size = 3) +
  geom_text(aes(label = sprintf("%.0f%%", self_sufficiency)),
            vjust = -1, size = 3, color = COLORS$pv) +
  scale_y_continuous(limits = c(0, NA), labels = \(x) paste0(x, "%")) +
  labs(
    title = "Monthly Self-Sufficiency",
    subtitle = "Share of consumption met by PV production",
    x = NULL,
    y = "Self-sufficiency (%)"
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1, size = 8))

save_plot(p2, "51_self_sufficiency.png")

# ============================================================
# Chart 3: Net grid dependency
# ============================================================

p3 <- ggplot(monthly, aes(x = year_month, y = net_grid,
                           fill = ifelse(net_grid >= 0, "import", "export"))) +
  geom_col() +
  scale_fill_manual(values = c("import" = COLORS$import, "export" = COLORS$export),
                    guide = "none") +
  geom_hline(yintercept = 0, linewidth = 0.3, color = "grey40") +
  labs(
    title = "Net Grid Dependency",
    subtitle = "Monthly net import (positive) or net export (negative)",
    x = NULL,
    y = "Net grid energy (kWh)"
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1, size = 8))

save_plot(p3, "51_net_grid.png")

cat("\nPlots saved to docs/analysis/\n")
