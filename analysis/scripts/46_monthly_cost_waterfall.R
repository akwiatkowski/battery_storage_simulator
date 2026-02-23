#!/usr/bin/env Rscript
# 46_monthly_cost_waterfall.R — Energy Cost Breakdown by Month
#
# Decomposes total energy cost into HP heating, HP DHW, baseload,
# PV self-consumption savings, and export revenue.

source("analysis/helpers/load_data.R")

library(tidyverse)
library(scales)

# ---------------------------------------------------------------------------
# 1. Load data
# ---------------------------------------------------------------------------

grid <- load_stats_sensor(GRID_SENSOR) |>
  distinct(hour_bucket, .keep_all = TRUE) |>
  select(hour_bucket, grid_avg = avg)

hp_heat <- load_stats_sensor(HP_HEAT_POWER) |>
  distinct(hour_bucket, .keep_all = TRUE) |>
  select(hour_bucket, hp_heat_avg = avg)

hp_dhw <- load_stats_sensor(HP_DHW_POWER) |>
  distinct(hour_bucket, .keep_all = TRUE) |>
  select(hour_bucket, hp_dhw_avg = avg)

hp_total <- load_stats_sensor(HP_CONSUMPTION) |>
  distinct(hour_bucket, .keep_all = TRUE) |>
  select(hour_bucket, hp_total_avg = avg)

pv <- load_stats_sensor(PV_SENSOR) |>
  distinct(hour_bucket, .keep_all = TRUE) |>
  select(hour_bucket, pv_avg = avg)

prices <- spot_prices |>
  select(hour_bucket, price)

# ---------------------------------------------------------------------------
# 2. Join all by hour_bucket, filter to hours with price data
# ---------------------------------------------------------------------------

combined <- grid |>
  inner_join(hp_heat, by = "hour_bucket") |>
  inner_join(hp_dhw, by = "hour_bucket") |>
  inner_join(hp_total, by = "hour_bucket") |>
  inner_join(pv, by = "hour_bucket") |>
  inner_join(prices, by = "hour_bucket") |>
  filter(!is.na(price))

# ---------------------------------------------------------------------------
# 3. Compute hourly energy and cost components
# ---------------------------------------------------------------------------

hourly_costs <- combined |>
  mutate(
    month = floor_date(hour_bucket, "month"),
    # Grid import power (W) — positive means importing
    grid_import_w = pmax(0, grid_avg),
    # Grid export power (W) — negative grid means exporting
    grid_export_w = pmax(0, -grid_avg),
    # PV production (W) — PV sensor reads positive when producing
    pv_production_w = pmax(0, pv_avg),
    # Self-consumed PV = PV production - export
    pv_self_consumed_w = pv_production_w - grid_export_w,
    pv_self_consumed_w = pmax(0, pv_self_consumed_w),
    # Energy in kWh (1 hour interval, W / 1000)
    grid_import_kwh = grid_import_w / 1000,
    grid_export_kwh = grid_export_w / 1000,
    pv_self_consumed_kwh = pv_self_consumed_w / 1000,
    # HP components (W → kWh)
    hp_heat_kwh = pmax(0, hp_heat_avg) / 1000,
    hp_dhw_kwh = pmax(0, hp_dhw_avg) / 1000,
    hp_total_kwh = pmax(0, hp_total_avg) / 1000,
    # Baseload = grid import - HP total consumption
    baseload_kwh = pmax(0, grid_import_kwh - hp_total_kwh),
    # Costs (kWh × PLN/kWh)
    hp_heat_cost = hp_heat_kwh * price,
    hp_dhw_cost = hp_dhw_kwh * price,
    baseload_cost = baseload_kwh * price,
    pv_savings = -(pv_self_consumed_kwh * price),
    export_revenue = -(grid_export_kwh * price),
    # Total grid import cost for per-kWh calculation
    total_import_cost = grid_import_kwh * price
  )

# ---------------------------------------------------------------------------
# 4. Monthly aggregation
# ---------------------------------------------------------------------------

monthly <- hourly_costs |>
  group_by(month) |>
  summarise(
    hp_heat_cost = sum(hp_heat_cost, na.rm = TRUE),
    hp_dhw_cost = sum(hp_dhw_cost, na.rm = TRUE),
    baseload_cost = sum(baseload_cost, na.rm = TRUE),
    pv_savings = sum(pv_savings, na.rm = TRUE),
    export_revenue = sum(export_revenue, na.rm = TRUE),
    total_import_cost = sum(total_import_cost, na.rm = TRUE),
    total_import_kwh = sum(grid_import_kwh, na.rm = TRUE),
    total_export_kwh = sum(grid_export_kwh, na.rm = TRUE),
    pv_self_consumed_kwh = sum(pv_self_consumed_kwh, na.rm = TRUE),
    .groups = "drop"
  ) |>
  mutate(
    net_cost = hp_heat_cost + hp_dhw_cost + baseload_cost + pv_savings + export_revenue,
    cost_per_kwh = if_else(total_import_kwh > 0, total_import_cost / total_import_kwh, NA_real_),
    month_label = format(month, "%Y-%m")
  )

# ---------------------------------------------------------------------------
# 5. Console output
# ---------------------------------------------------------------------------

cat("\n=== Monthly Energy Cost Breakdown (PLN) ===\n\n")
monthly |>
  mutate(across(where(is.numeric) & !matches("month"), ~ round(.x, 2))) |>
  select(month_label, hp_heat_cost, hp_dhw_cost, baseload_cost,
         pv_savings, export_revenue, net_cost, cost_per_kwh) |>
  print(n = Inf, width = Inf)

cat("\n=== Annual Totals ===\n")
annual <- monthly |>
  summarise(
    hp_heat_cost = sum(hp_heat_cost),
    hp_dhw_cost = sum(hp_dhw_cost),
    baseload_cost = sum(baseload_cost),
    pv_savings = sum(pv_savings),
    export_revenue = sum(export_revenue),
    net_cost = sum(net_cost),
    total_kwh = sum(total_import_kwh)
  )
cat(sprintf("  HP Heating:     %8.2f PLN\n", annual$hp_heat_cost))
cat(sprintf("  HP DHW:         %8.2f PLN\n", annual$hp_dhw_cost))
cat(sprintf("  Baseload:       %8.2f PLN\n", annual$baseload_cost))
cat(sprintf("  PV Savings:     %8.2f PLN\n", annual$pv_savings))
cat(sprintf("  Export Revenue: %8.2f PLN\n", annual$export_revenue))
cat(sprintf("  Net Cost:       %8.2f PLN\n", annual$net_cost))
cat(sprintf("  Total Import:   %8.1f kWh\n\n", annual$total_kwh))

# ---------------------------------------------------------------------------
# 6. Chart 1: Stacked bar — monthly cost breakdown
# ---------------------------------------------------------------------------

cost_long <- monthly |>
  select(month, hp_heat_cost, hp_dhw_cost, baseload_cost, pv_savings, export_revenue) |>
  pivot_longer(-month, names_to = "category", values_to = "cost") |>
  mutate(
    category = factor(category,
      levels = c("baseload_cost", "hp_heat_cost", "hp_dhw_cost", "pv_savings", "export_revenue"),
      labels = c("Baseload", "HP Heating", "HP DHW", "PV Savings", "Export Revenue")
    )
  )

category_colors <- c(
  "HP Heating"     = COLORS$heat_pump,
  "HP DHW"         = COLORS$discharge,
  "Baseload"       = COLORS$import,
  "PV Savings"     = COLORS$export,
  "Export Revenue"  = COLORS$pv
)

p1 <- ggplot(cost_long, aes(x = month, y = cost, fill = category)) +
  geom_col(position = "stack", width = 25) +
  geom_hline(yintercept = 0, linewidth = 0.4, color = COLORS$muted) +
  scale_fill_manual(values = category_colors) +
  scale_x_datetime(date_labels = "%b\n%Y", date_breaks = "2 months") +
  scale_y_continuous(labels = label_number(suffix = " PLN")) +
  labs(
    title = "Monthly Energy Cost Breakdown",
    subtitle = "Positive = cost, Negative = savings/revenue",
    x = NULL,
    y = "Cost (PLN)",
    fill = NULL
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p1, "46_cost_breakdown.png")

# ---------------------------------------------------------------------------
# 7. Chart 2: Cost per kWh trend
# ---------------------------------------------------------------------------

p2 <- ggplot(monthly, aes(x = month, y = cost_per_kwh)) +
  geom_line(color = COLORS$import, linewidth = 0.8) +
  geom_point(color = COLORS$import, size = 2.5) +
  scale_x_datetime(date_labels = "%b\n%Y", date_breaks = "2 months") +
  scale_y_continuous(labels = label_number(suffix = " PLN/kWh", accuracy = 0.01)) +
  labs(
    title = "Weighted Average Import Price",
    subtitle = "Total grid import cost / total grid import kWh per month",
    x = NULL,
    y = "Price (PLN/kWh)"
  ) +
  theme_energy()

save_plot(p2, "46_cost_per_kwh.png")

# ---------------------------------------------------------------------------
# 8. Chart 3: Annual category share (donut)
# ---------------------------------------------------------------------------

annual_shares <- monthly |>
  summarise(
    `HP Heating` = sum(hp_heat_cost),
    `HP DHW` = sum(hp_dhw_cost),
    Baseload = sum(baseload_cost),
    `PV Savings` = sum(pv_savings),
    `Export Revenue` = sum(export_revenue),
    .groups = "drop"
  ) |>
  pivot_longer(everything(), names_to = "category", values_to = "cost") |>
  mutate(
    abs_cost = abs(cost),
    sign = if_else(cost >= 0, "Cost", "Saving"),
    pct = abs_cost / sum(abs_cost) * 100,
    label = sprintf("%s\n%.0f PLN (%.0f%%)", category, cost, pct),
    category = factor(category,
      levels = c("Baseload", "HP Heating", "HP DHW", "PV Savings", "Export Revenue")
    )
  )

p3 <- ggplot(annual_shares, aes(x = 2, y = abs_cost, fill = category)) +
  geom_col(width = 1, color = "white", linewidth = 0.5) +
  coord_polar(theta = "y") +
  xlim(0.5, 2.5) +
  scale_fill_manual(values = category_colors) +
  geom_text(
    aes(label = sprintf("%.0f%%", pct)),
    position = position_stack(vjust = 0.5),
    size = 3.2, color = "white", fontface = "bold"
  ) +
  labs(
    title = "Annual Energy Cost Share",
    subtitle = sprintf(
      "Total gross: %.0f PLN cost, %.0f PLN savings → %.0f PLN net",
      sum(annual_shares$cost[annual_shares$cost > 0]),
      sum(annual_shares$cost[annual_shares$cost < 0]),
      sum(annual_shares$cost)
    ),
    fill = NULL
  ) +
  theme_energy() +
  theme(
    axis.text = element_blank(),
    axis.title = element_blank(),
    axis.ticks = element_blank(),
    panel.grid = element_blank(),
    legend.position = "bottom"
  )

save_plot(p3, "46_category_share.png")

cat("Done. Saved 3 plots to docs/analysis/\n")
