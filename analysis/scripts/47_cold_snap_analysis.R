# ============================================================================
# 47_cold_snap_analysis.R — Extreme Cold Deep Dive
# ============================================================================
# WHAT:    Identifies extended cold periods (<-5°C for 24+ hours) and analyzes
#          HP performance, indoor stability, COP, and heating cost during
#          these extreme events vs normal winter operation.
#
# INPUTS:  load_stats_sensor() for HP data and room temps
#          load_weather() for outdoor temperature
#          detect_cold_snaps() for event detection
#          spot_prices for cost analysis
#
# OUTPUTS: docs/analysis/47_cold_snap_timeline.png    — multi-panel top 3 events
#          docs/analysis/47_capacity_utilization.png   — compressor speed vs temp
#          docs/analysis/47_indoor_stability.png       — setpoint deviation
#          docs/analysis/47_cost_spike.png             — cost distribution
# ============================================================================

source("analysis/helpers/load_data.R")

cat("=== Script 47: Cold Snap Analysis ===\n\n")

# ============================================================================
# 1. Load data
# ============================================================================
weather <- load_weather()
hp_power <- load_stats_sensor(HP_HEAT_POWER)
hp_consumption <- load_stats_sensor(HP_CONSUMPTION)
hp_cop <- load_stats_sensor(HP_COP_SENSOR)
hp_compressor <- load_stats_sensor(HP_COMPRESSOR_SPEED)

room_living <- load_stats_sensor(NETATMO_LIVING_TEMP)
room_kitchen <- load_stats_sensor(TEMP_KITCHEN)
room_office1 <- load_stats_sensor(TEMP_OFFICE1)
room_bedroom1 <- load_stats_sensor(TEMP_BEDROOM1)
room_bedroom2 <- load_stats_sensor(TEMP_BEDROOM2)
room_office2 <- load_stats_sensor(TEMP_OFFICE2)
room_bathroom <- load_stats_sensor(TEMP_BATHROOM)

# ============================================================================
# 2. Detect cold snaps
# ============================================================================
snaps <- detect_cold_snaps(weather, threshold = -5, min_hours = 24)
cat(sprintf("Cold snaps found (threshold=-5C, min_hours=24): %d\n", nrow(snaps)))

if (nrow(snaps) < 2) {
  cat("Fewer than 2 snaps -- relaxing to threshold=-3C, min_hours=12\n")
  snaps <- detect_cold_snaps(weather, threshold = -3, min_hours = 12)
  cat(sprintf("Cold snaps found (threshold=-3C, min_hours=12): %d\n", nrow(snaps)))
}

if (nrow(snaps) == 0) {
  cat("No cold snaps detected. Exiting.\n")
  quit(save = "no")
}

# ============================================================================
# 3. Build indoor average temperature
# ============================================================================
indoor_avg <- room_living |>
  select(hour_bucket, living = avg) |>
  left_join(room_kitchen |> select(hour_bucket, kitchen = avg), by = "hour_bucket") |>
  left_join(room_office1 |> select(hour_bucket, office1 = avg), by = "hour_bucket") |>
  left_join(room_bedroom1 |> select(hour_bucket, bedroom1 = avg), by = "hour_bucket") |>
  left_join(room_bedroom2 |> select(hour_bucket, bedroom2 = avg), by = "hour_bucket") |>
  left_join(room_office2 |> select(hour_bucket, office2 = avg), by = "hour_bucket") |>
  left_join(room_bathroom |> select(hour_bucket, bathroom = avg), by = "hour_bucket") |>
  rowwise() |>
  mutate(indoor_avg = mean(c_across(living:bathroom), na.rm = TRUE)) |>
  ungroup() |>
  select(hour_bucket, indoor_avg)

# ============================================================================
# 4. Build combined hourly dataset
# ============================================================================
combined <- weather |>
  select(hour_bucket, outdoor_temp) |>
  left_join(hp_power |> select(hour_bucket, hp_heat_w = avg), by = "hour_bucket") |>
  left_join(hp_consumption |> select(hour_bucket, hp_cons_w = avg), by = "hour_bucket") |>
  left_join(hp_cop |> select(hour_bucket, cop = avg), by = "hour_bucket") |>
  left_join(hp_compressor |> select(hour_bucket, compressor_pct = avg), by = "hour_bucket") |>
  left_join(indoor_avg, by = "hour_bucket") |>
  left_join(spot_prices |> select(hour_bucket, price), by = "hour_bucket") |>
  mutate(
    hp_cons_kwh = hp_cons_w / 1000,
    hourly_cost = hp_cons_kwh * price
  )

# ============================================================================
# 5. Tag hours with cold snap membership
# ============================================================================
combined <- combined |> mutate(snap_id = NA_integer_, period = NA_character_)

for (i in seq_len(nrow(snaps))) {
  mask <- combined$hour_bucket >= snaps$start[i] & combined$hour_bucket <= snaps$end[i]
  combined$snap_id[mask] <- snaps$snap_id[i]
  combined$period[mask] <- "Cold Snap"
}

combined <- combined |>
  mutate(period = case_when(
    !is.na(period) ~ period,
    outdoor_temp < 5 ~ "Normal Winter",
    TRUE ~ NA_character_
  ))

# ============================================================================
# Console: Cold snap summary
# ============================================================================
snap_summary <- combined |>
  filter(period == "Cold Snap") |>
  group_by(snap_id) |>
  summarize(
    start = min(hour_bucket),
    end = max(hour_bucket),
    duration_h = n(),
    min_temp = min(outdoor_temp, na.rm = TRUE),
    mean_temp = mean(outdoor_temp, na.rm = TRUE),
    mean_cop = mean(cop, na.rm = TRUE),
    total_kwh = sum(hp_cons_kwh, na.rm = TRUE),
    total_cost = sum(hourly_cost, na.rm = TRUE),
    .groups = "drop"
  ) |>
  arrange(min_temp)

cat("\n=== Cold Snap Summary ===\n")
snap_summary |>
  mutate(
    start = format(start, "%Y-%m-%d %H:%M"),
    end = format(end, "%Y-%m-%d %H:%M"),
    across(c(min_temp, mean_temp, mean_cop), ~ round(., 2)),
    total_kwh = round(total_kwh, 1),
    total_cost = round(total_cost, 2)
  ) |>
  print(n = Inf, width = Inf)

# ============================================================================
# Chart 1: Cold snap timeline — top 3 coldest events
# ============================================================================
top3_ids <- snap_summary |>
  slice_min(min_temp, n = min(3, nrow(snap_summary))) |>
  pull(snap_id)

top3_snaps <- snaps |>
  filter(snap_id %in% top3_ids) |>
  arrange(min_temp) |>
  mutate(snap_label = sprintf("Snap %d: %s (min %.1f°C)",
                              row_number(),
                              format(start, "%b %d"),
                              min_temp))

# Build labelled timeline data with 6h context padding
timeline_data <- map_dfr(seq_len(nrow(top3_snaps)), function(i) {
  s <- top3_snaps[i, ]
  combined |>
    filter(hour_bucket >= (s$start - hours(6)),
           hour_bucket <= (s$end + hours(6))) |>
    mutate(snap_label = s$snap_label)
})

# Pivot to long format for faceting
timeline_long <- timeline_data |>
  mutate(hp_heat_kw = hp_heat_w / 1000) |>
  select(hour_bucket, snap_label, outdoor_temp, hp_heat_kw, cop, indoor_avg) |>
  pivot_longer(
    cols = c(outdoor_temp, hp_heat_kw, cop, indoor_avg),
    names_to = "metric", values_to = "value"
  ) |>
  mutate(metric = factor(metric,
    levels = c("outdoor_temp", "hp_heat_kw", "cop", "indoor_avg"),
    labels = c("Outdoor Temp (°C)", "HP Heat (kW)", "COP", "Indoor Avg (°C)")
  ))

metric_colors <- c(
  "Outdoor Temp (°C)" = COLORS$charge,
  "HP Heat (kW)" = COLORS$heat_pump,
  "COP" = COLORS$export,
  "Indoor Avg (°C)" = COLORS$import
)

p1 <- ggplot(timeline_long, aes(x = hour_bucket, y = value, color = metric)) +
  geom_line(linewidth = 0.6) +
  facet_grid(metric ~ snap_label, scales = "free_y", switch = "y") +
  scale_color_manual(values = metric_colors, guide = "none") +
  labs(
    title = "Cold Snap Timeline — Top 3 Coldest Events",
    subtitle = "Outdoor temp, HP output, COP, and indoor temp during extreme cold",
    x = NULL, y = NULL
  ) +
  theme_energy() +
  theme(
    strip.placement = "outside",
    strip.text.y.left = element_text(angle = 0, hjust = 1),
    axis.text.x = element_text(angle = 45, hjust = 1)
  )

save_plot(p1, "47_cold_snap_timeline.png", width = 14, height = 10)

# ============================================================================
# Chart 2: HP capacity utilization — compressor speed vs outdoor temp
# ============================================================================
heating_data <- combined |>
  filter(!is.na(compressor_pct), compressor_pct > 0, !is.na(period)) |>
  mutate(period = factor(period, levels = c("Cold Snap", "Normal Winter")))

p2 <- ggplot(heating_data, aes(x = outdoor_temp, y = compressor_pct, color = period)) +
  geom_point(alpha = 0.15, size = 0.8) +
  geom_smooth(method = "loess", se = FALSE, linewidth = 1.2, span = 0.5) +
  scale_color_manual(values = c("Cold Snap" = COLORS$import, "Normal Winter" = COLORS$muted)) +
  labs(
    title = "HP Compressor Speed vs Outdoor Temperature",
    subtitle = "Capacity utilization during cold snaps vs normal winter operation",
    x = "Outdoor Temperature (°C)",
    y = "Compressor Speed (%)",
    color = NULL
  ) +
  theme_energy() +
  theme(legend.position = "top")

save_plot(p2, "47_capacity_utilization.png")

# ============================================================================
# Chart 3: Indoor stability — deviation from 21°C setpoint
# ============================================================================
stability_data <- combined |>
  filter(!is.na(indoor_avg), !is.na(period)) |>
  mutate(
    deviation = indoor_avg - 21,
    period = factor(period, levels = c("Cold Snap", "Normal Winter"))
  )

p3 <- ggplot(stability_data, aes(x = period, y = deviation, fill = period)) +
  geom_boxplot(width = 0.5, outlier.alpha = 0.2, outlier.size = 0.8) +
  geom_hline(yintercept = 0, linetype = "dashed", color = COLORS$muted) +
  scale_fill_manual(
    values = c("Cold Snap" = COLORS$import, "Normal Winter" = COLORS$charge),
    guide = "none"
  ) +
  labs(
    title = "Indoor Temperature Stability",
    subtitle = "Deviation from 21°C setpoint during cold snaps vs normal winter",
    x = NULL,
    y = "Indoor Temp - 21°C (°C)"
  ) +
  theme_energy()

save_plot(p3, "47_indoor_stability.png")

# ============================================================================
# Chart 4: Cost spike — hourly heating cost distribution
# ============================================================================
cost_data <- combined |>
  filter(!is.na(hourly_cost), hourly_cost > 0, !is.na(period)) |>
  mutate(period = factor(period, levels = c("Cold Snap", "Normal Winter")))

p4 <- ggplot(cost_data, aes(x = period, y = hourly_cost, fill = period)) +
  geom_violin(alpha = 0.7, draw_quantiles = c(0.25, 0.5, 0.75)) +
  scale_fill_manual(
    values = c("Cold Snap" = COLORS$discharge, "Normal Winter" = COLORS$muted),
    guide = "none"
  ) +
  labs(
    title = "Hourly Heating Cost Distribution",
    subtitle = "Cold snaps vs typical winter days",
    x = NULL,
    y = "Hourly HP Cost (PLN)"
  ) +
  theme_energy()

save_plot(p4, "47_cost_spike.png")

cat("\n=== Script 47 complete ===\n")
