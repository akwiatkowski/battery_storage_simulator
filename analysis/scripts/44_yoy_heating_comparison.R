source("analysis/helpers/load_data.R")

# --- Heating seasons ---
heating_seasons <- define_heating_seasons()

season_colors <- c(
  "2024-25" = COLORS$charge,
  "2025-26" = COLORS$import
)

month_order <- c("Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr")

assign_season <- function(df) {
  rows <- list()
  for (sid in names(heating_seasons)) {
    range <- heating_seasons[[sid]]
    rows[[sid]] <- df |>
      filter(hour_bucket >= range[1], hour_bucket < range[2] + days(1)) |>
      mutate(season_id = sid)
  }
  bind_rows(rows)
}

# --- Load data ---
hp_heat <- load_stats_sensor(HP_HEAT_POWER) |>
  rename(heat_w = avg)

hp_consumption <- load_stats_sensor(HP_CONSUMPTION) |>
  rename(consumption_w = avg)

hp_cop <- load_stats_sensor(HP_COP_SENSOR) |>
  rename(cop = avg) |>
  filter(cop > 0.8, cop < 10)

hp_outside <- load_stats_sensor(HP_OUTSIDE_TEMP) |>
  rename(outside_temp = avg)

weather <- load_weather() |>
  select(hour_bucket, outdoor_temp)

# Room temperature sensors — average across all available
room_sensors <- c(NETATMO_LIVING_TEMP, TEMP_KITCHEN, TEMP_OFFICE1)
room_temps <- map(room_sensors, \(sid) {
  load_stats_sensor(sid) |>
    select(hour_bucket, avg)
}) |>
  bind_rows() |>
  summarise(indoor_temp = mean(avg, na.rm = TRUE), .by = hour_bucket)

# --- Assign seasons ---
hp_heat_s <- assign_season(hp_heat)
hp_consumption_s <- assign_season(hp_consumption)
hp_cop_s <- assign_season(hp_cop)
weather_s <- assign_season(weather)
room_temps_s <- assign_season(room_temps)

# Cost: join consumption with spot prices
hp_cost_s <- hp_consumption_s |>
  inner_join(spot_prices, by = "hour_bucket") |>
  mutate(cost_pln = consumption_w / 1000 * price)

# Month label helper
month_label <- function(dt) {
  factor(format(dt, "%b"), levels = month_order)
}

# ============================================================
# Chart 1: Monthly KPI comparison (faceted bar chart)
# ============================================================

kpi_heat <- hp_heat_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month)) |>
  summarise(value = sum(heat_w, na.rm = TRUE) / 1000, .by = c(season_id, month)) |>
  mutate(metric = "Heating (kWh)")

kpi_cop <- hp_cop_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month)) |>
  summarise(value = mean(cop, na.rm = TRUE), .by = c(season_id, month)) |>
  mutate(metric = "Mean COP")

kpi_indoor <- room_temps_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month)) |>
  summarise(value = mean(indoor_temp, na.rm = TRUE), .by = c(season_id, month)) |>
  mutate(metric = "Indoor Temp (\u00b0C)")

kpi_cost <- hp_cost_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month)) |>
  summarise(value = sum(cost_pln, na.rm = TRUE), .by = c(season_id, month)) |>
  mutate(metric = "Cost (PLN)")

kpi_all <- bind_rows(kpi_heat, kpi_cop, kpi_indoor, kpi_cost) |>
  mutate(metric = factor(metric, levels = c(
    "Heating (kWh)", "Mean COP", "Indoor Temp (\u00b0C)", "Cost (PLN)"
  )))

p1 <- ggplot(kpi_all, aes(x = month, y = value, fill = season_id)) +
  geom_col(position = "dodge", width = 0.7) +
  facet_wrap(~metric, scales = "free_y", ncol = 2) +
  scale_fill_manual(values = season_colors, name = "Season") +
  labs(
    title = "Monthly Heating KPIs by Season",
    x = NULL, y = NULL
  ) +
  theme_energy() +
  theme(legend.position = "top")

save_plot(p1, "44_monthly_kpi.png")

# ============================================================
# Chart 2: Heating energy vs outdoor temperature
# ============================================================

daily_heat <- hp_heat_s |>
  mutate(date = as.Date(hour_bucket)) |>
  summarise(
    heat_kwh = sum(heat_w, na.rm = TRUE) / 1000,
    season_id = first(season_id),
    .by = c(date, season_id)
  )

daily_temp <- weather_s |>
  mutate(date = as.Date(hour_bucket)) |>
  summarise(
    mean_temp = mean(outdoor_temp, na.rm = TRUE),
    season_id = first(season_id),
    .by = c(date, season_id)
  )

daily_scatter <- daily_heat |>
  inner_join(daily_temp, by = c("date", "season_id"))

p2 <- ggplot(daily_scatter, aes(x = mean_temp, y = heat_kwh, color = season_id)) +
  geom_point(alpha = 0.3, size = 1) +
  geom_smooth(method = "loess", span = 0.5, se = FALSE, linewidth = 1.2) +
  scale_color_manual(values = season_colors, name = "Season") +
  labs(
    title = "Daily Heating Energy vs Outdoor Temperature",
    x = "Mean Outdoor Temp (\u00b0C)",
    y = "Heating (kWh/day)"
  ) +
  theme_energy() +
  theme(legend.position = "top")

save_plot(p2, "44_energy_vs_temp.png")

# ============================================================
# Chart 3: COP evolution — monthly boxplots
# ============================================================

cop_monthly <- hp_cop_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month))

p3 <- ggplot(cop_monthly, aes(x = month, y = cop, fill = season_id)) +
  geom_boxplot(outlier.alpha = 0.2, outlier.size = 0.5) +
  scale_fill_manual(values = season_colors, name = "Season") +
  labs(
    title = "COP Distribution by Month and Season",
    x = NULL, y = "COP"
  ) +
  theme_energy() +
  theme(legend.position = "top")

save_plot(p3, "44_cop_evolution.png")

# ============================================================
# Chart 4: Degree-day normalized heating
# ============================================================

daily_hdd <- weather_s |>
  mutate(date = as.Date(hour_bucket)) |>
  summarise(
    mean_temp = mean(outdoor_temp, na.rm = TRUE),
    season_id = first(season_id),
    .by = c(date, season_id)
  ) |>
  mutate(hdd = pmax(0, 15.5 - mean_temp))

monthly_hdd <- daily_hdd |>
  mutate(month = month_label(date)) |>
  filter(!is.na(month)) |>
  summarise(hdd = sum(hdd, na.rm = TRUE), .by = c(season_id, month))

monthly_heat <- hp_heat_s |>
  mutate(month = month_label(hour_bucket)) |>
  filter(!is.na(month)) |>
  summarise(heat_kwh = sum(heat_w, na.rm = TRUE) / 1000, .by = c(season_id, month))

normalized <- monthly_heat |>
  inner_join(monthly_hdd, by = c("season_id", "month")) |>
  mutate(kwh_per_hdd = if_else(hdd > 0, heat_kwh / hdd, NA_real_))

p4 <- ggplot(normalized, aes(x = month, y = kwh_per_hdd, fill = season_id)) +
  geom_col(position = "dodge", width = 0.7) +
  scale_fill_manual(values = season_colors, name = "Season") +
  labs(
    title = "Heating Intensity: kWh per Heating Degree-Day",
    x = NULL, y = "kWh / HDD"
  ) +
  theme_energy() +
  theme(legend.position = "top")

save_plot(p4, "44_degree_day_normalized.png")

# ============================================================
# Console summary
# ============================================================

season_summary <- daily_heat |>
  summarise(total_heat_kwh = sum(heat_kwh, na.rm = TRUE), .by = season_id)

season_cost <- hp_cost_s |>
  summarise(total_cost_pln = sum(cost_pln, na.rm = TRUE), .by = season_id)

season_cop <- hp_cop_s |>
  summarise(mean_cop = mean(cop, na.rm = TRUE), .by = season_id)

season_hdd <- daily_hdd |>
  summarise(total_hdd = sum(hdd, na.rm = TRUE), .by = season_id)

summary_table <- season_summary |>
  left_join(season_cost, by = "season_id") |>
  left_join(season_cop, by = "season_id") |>
  left_join(season_hdd, by = "season_id") |>
  mutate(
    kwh_per_hdd = total_heat_kwh / total_hdd,
    pln_per_hdd = total_cost_pln / total_hdd
  ) |>
  arrange(season_id)

cat("\n=== Year-over-Year Heating Season Summary ===\n\n")
print(as.data.frame(summary_table), digits = 3, row.names = FALSE)
cat("\n")
