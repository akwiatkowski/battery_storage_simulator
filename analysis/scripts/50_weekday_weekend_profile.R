source("analysis/helpers/load_data.R")

library(tidyverse)
library(lubridate)

# --- Load sensor data ---
hp_heat <- load_stats_sensor(HP_HEAT_POWER)
hp_dhw  <- load_stats_sensor(HP_DHW_POWER)
pv      <- load_stats_sensor(PV_SENSOR)

# --- Join all sensors by hour_bucket ---
combined <- hourly |>
  select(hour_bucket, avg_power, price) |>
  left_join(hp_heat |> select(hour_bucket, hp_heat = avg), by = "hour_bucket") |>
  left_join(hp_dhw  |> select(hour_bucket, hp_dhw = avg),  by = "hour_bucket") |>
  left_join(pv      |> select(hour_bucket, pv_power = avg), by = "hour_bucket") |>
  mutate(
    hp_heat  = replace_na(hp_heat, 0),
    hp_dhw   = replace_na(hp_dhw, 0),
    pv_power = replace_na(pv_power, 0)
  )

# --- Classify day type ---
holidays <- polish_holidays()

combined <- combined |>
  mutate(
    date     = as.Date(hour_bucket),
    wday     = wday(hour_bucket, week_start = 1),  # Mon=1, Sun=7
    wday_lab = wday(hour_bucket, label = TRUE, week_start = 1),
    is_holiday = date %in% holidays,
    day_type = if_else(wday >= 6 | is_holiday, "Weekend / Holiday", "Weekday"),
    hour     = hour(hour_bucket)
  )

# --- Derived columns ---
combined <- combined |>
  mutate(
    grid_import = pmax(0, avg_power),
    grid_export = pmax(0, -avg_power),
    baseload    = pmax(0, grid_import - hp_heat - hp_dhw),
    total_consumption = baseload + hp_heat + hp_dhw
  )

# ============================================================
# Chart 1: Hourly profile comparison — stacked area by day_type
# ============================================================
profiles <- combined |>
  group_by(day_type, hour) |>
  summarise(
    hp_heat  = mean(hp_heat),
    hp_dhw   = mean(hp_dhw),
    baseload = mean(baseload),
    pv       = -mean(pv_power),   # negative for area below zero
    .groups  = "drop"
  )

profiles_long <- profiles |>
  pivot_longer(
    cols      = c(hp_heat, hp_dhw, baseload),
    names_to  = "component",
    values_to = "power"
  ) |>
  mutate(
    component = factor(component,
      levels = c("hp_heat", "hp_dhw", "baseload"),
      labels = c("HP Heating", "HP DHW", "Baseload")
    )
  )

p1 <- ggplot() +
  geom_area(
    data = profiles_long,
    aes(x = hour, y = power, fill = component),
    position = "stack"
  ) +
  geom_area(
    data = profiles,
    aes(x = hour, y = pv),
    fill = COLORS$pv, alpha = 0.7
  ) +
  geom_hline(yintercept = 0, linewidth = 0.3) +
  facet_wrap(~day_type) +
  scale_fill_manual(
    values = c(
      "HP Heating" = COLORS$heat_pump,
      "HP DHW"     = COLORS$discharge,
      "Baseload"   = COLORS$import
    )
  ) +
  scale_x_continuous(breaks = seq(0, 23, 3)) +
  labs(
    title    = "Hourly Energy Profiles: Weekday vs Weekend",
    subtitle = "Stacked consumption components with PV production (negative)",
    x        = "Hour of day",
    y        = "Power (W)",
    fill     = NULL
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p1, "50_hourly_profiles.png", width = 14, height = 7)

# ============================================================
# Chart 2: Self-consumption rate by day of week
# ============================================================
daily_sc <- combined |>
  filter(pv_power > 0 | grid_export > 0) |>
  mutate(
    pv_self_consumed = pmin(pv_power, pmax(0, total_consumption))
  ) |>
  group_by(date, wday_lab, day_type) |>
  summarise(
    total_pv       = sum(pv_power),
    total_export   = sum(grid_export),
    total_self     = sum(pv_self_consumed),
    .groups        = "drop"
  ) |>
  filter(total_pv > 0)

dow_sc <- daily_sc |>
  group_by(wday_lab, day_type) |>
  summarise(
    sc_rate = 1 - sum(total_export) / sum(total_pv),
    .groups = "drop"
  )

p2 <- ggplot(dow_sc, aes(x = wday_lab, y = sc_rate, fill = day_type)) +
  geom_col(width = 0.7) +
  scale_fill_manual(values = c(
    "Weekday"            = COLORS$charge,
    "Weekend / Holiday"  = COLORS$discharge
  )) +
  scale_y_continuous(labels = scales::percent_format(), limits = c(0, NA)) +
  labs(
    title    = "PV Self-Consumption Rate by Day of Week",
    subtitle = "Self-consumption = 1 - export / production",
    x        = NULL,
    y        = "Self-consumption rate",
    fill     = NULL
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p2, "50_self_consumption.png")

# ============================================================
# Chart 3: Price-weighted efficiency by day of week
# ============================================================
dow_cost <- combined |>
  filter(grid_import > 0, !is.na(price)) |>
  group_by(wday_lab, day_type) |>
  summarise(
    avg_cost_per_kwh = sum(grid_import / 1000 * price) / sum(grid_import / 1000),
    .groups = "drop"
  )

p3 <- ggplot(dow_cost, aes(x = wday_lab, y = avg_cost_per_kwh, fill = day_type)) +
  geom_col(width = 0.7) +
  scale_fill_manual(values = c(
    "Weekday"            = COLORS$charge,
    "Weekend / Holiday"  = COLORS$discharge
  )) +
  labs(
    title    = "Average Import Cost per kWh by Day of Week",
    subtitle = "Price-weighted grid import efficiency",
    x        = NULL,
    y        = "PLN / kWh",
    fill     = NULL
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p3, "50_price_efficiency.png")

# ============================================================
# Console summary
# ============================================================
summary_stats <- combined |>
  group_by(date, day_type) |>
  summarise(
    daily_consumption = sum(total_consumption) / 1000,
    daily_pv          = sum(pv_power) / 1000,
    daily_export      = sum(grid_export) / 1000,
    .groups           = "drop"
  ) |>
  group_by(day_type) |>
  summarise(
    avg_consumption_kwh = mean(daily_consumption),
    avg_pv_kwh          = mean(daily_pv),
    avg_export_kwh      = mean(daily_export),
    self_consumption_pct = (1 - sum(daily_export) / sum(daily_pv)) * 100,
    n_days              = n(),
    .groups             = "drop"
  )

cat("\n=== Weekday vs Weekend/Holiday Summary ===\n\n")
for (i in seq_len(nrow(summary_stats))) {
  row <- summary_stats[i, ]
  cat(sprintf(
    "%s (n=%d days):\n  Avg daily consumption: %.1f kWh\n  Avg daily PV:          %.1f kWh\n  Self-consumption:      %.1f%%\n\n",
    row$day_type, row$n_days,
    row$avg_consumption_kwh,
    row$avg_pv_kwh,
    row$self_consumption_pct
  ))
}
