source("analysis/helpers/load_data.R")

library(tidyverse)
library(lubridate)
library(scales)

cat("=== Script 49: Thermal Pre-Charging Economics ===\n\n")

# Thermal model parameters
TAU_HOURS <- 145.7
HEAT_LOSS_WC <- 57.3
DECAY_PER_HOUR <- 1 / TAU_HOURS  # ~0.7%/h

# Load data
hp_heat <- load_stats_sensor(HP_HEAT_POWER)
hp_cop <- load_stats_sensor(HP_COP_SENSOR)
weather <- load_weather()

cat("HP heat power rows:", nrow(hp_heat), "\n")
cat("HP COP rows:", nrow(hp_cop), "\n")
cat("Spot prices rows:", nrow(spot_prices), "\n")

# Join all data by hour_bucket
hourly <- hp_heat |>
  select(hour_bucket, hp_power = avg) |>
  inner_join(
    hp_cop |> select(hour_bucket, cop = avg),
    by = "hour_bucket"
  ) |>
  inner_join(
    spot_prices |> select(hour_bucket, price),
    by = "hour_bucket"
  ) |>
  inner_join(
    weather |> select(hour_bucket, outdoor_temp),
    by = "hour_bucket"
  ) |>
  filter(!is.na(hp_power), !is.na(cop), !is.na(price), !is.na(outdoor_temp)) |>
  filter(cop > 0.5, hp_power >= 0) |>
  mutate(
    date = as_date(hour_bucket),
    hour = hour(hour_bucket),
    month = month(hour_bucket, label = TRUE),
    effective_cost = price / cop,
    hourly_cost_pln = hp_power * price / 1000,
    thermal_kwh = hp_power * cop / 1000
  )

cat("Joined hourly rows:", nrow(hourly), "\n")

# Filter heating season: daily mean outdoor temp < 10C
daily_temp <- hourly |>
  group_by(date) |>
  summarise(
    daily_mean_temp = mean(outdoor_temp, na.rm = TRUE),
    n_hours = n(),
    .groups = "drop"
  )

heating_days <- daily_temp |>
  filter(daily_mean_temp < 10, n_hours >= 20) |>
  pull(date)

cat("Heating season days (mean < 10C, >=20h data):", length(heating_days), "\n\n")

hourly_heating <- hourly |>
  filter(date %in% heating_days)

# --- Compute daily savings ---
# For each day: actual cost vs optimal allocation
# Optimal: redistribute the same total thermal energy to cheapest hours
# Key: each hour has a max thermal capacity (based on max observed HP output × COP)
# but can be run at any level up to that max. We fill cheapest hours first.

# Max thermal output per hour (use P95 of observed HP output as practical max)
max_hp_w <- quantile(hourly_heating$hp_power, 0.95, na.rm = TRUE)
cat(sprintf("Max HP capacity (P95): %.0f W\n", max_hp_w))

compute_optimal_cost <- function(df, max_w) {
  needed <- sum(df$thermal_kwh)
  # Sort by effective cost (cheapest first)
  df <- df |> arrange(effective_cost)
  remaining <- needed
  cost <- 0
  for (i in seq_len(nrow(df))) {
    if (remaining <= 0) break
    max_thermal <- max_w * df$cop[i] / 1000
    deliver <- min(remaining, max_thermal)
    cost <- cost + (deliver / df$cop[i]) * df$price[i]
    remaining <- remaining - deliver
  }
  cost
}

daily_savings <- hourly_heating |>
  group_by(date) |>
  group_modify(~ {
    tibble(
      actual_cost = sum(.x$hourly_cost_pln),
      optimal_cost = compute_optimal_cost(.x, max_hp_w),
      total_thermal_kwh = sum(.x$thermal_kwh),
      daily_mean_temp = mean(.x$outdoor_temp),
      n_hours = nrow(.x)
    )
  }) |>
  ungroup() |>
  mutate(
    savings = pmax(actual_cost - optimal_cost, 0),
    month = month(date, label = TRUE),
    month_num = month(date)
  )

# Apply decay penalty: pre-charging loses ~0.7%/h stored energy
# Average pre-charge shift ~3-4 hours => ~2-3% energy loss
# Reduce savings by estimated 5% to account for thermal losses
THERMAL_LOSS_FACTOR <- 0.95
daily_savings <- daily_savings |>
  mutate(savings_adj = savings * THERMAL_LOSS_FACTOR)

# --- Console output ---
cat("--- Monthly Savings Breakdown ---\n")
monthly_summary <- daily_savings |>
  mutate(yr_month = floor_date(date, "month")) |>
  group_by(yr_month) |>
  summarise(
    days = n(),
    total_savings = sum(savings_adj),
    avg_daily = mean(savings_adj),
    total_actual = sum(actual_cost),
    pct_savings = total_savings / total_actual * 100,
    .groups = "drop"
  )

monthly_summary |>
  mutate(label = format(yr_month, "%Y-%m")) |>
  select(label, days, total_savings, avg_daily, pct_savings) |>
  mutate(across(c(total_savings, avg_daily), ~ round(.x, 2)),
         pct_savings = round(pct_savings, 1)) |>
  print(n = 50)

season_total <- sum(daily_savings$savings_adj)
season_actual <- sum(daily_savings$actual_cost)
cat(sprintf("\nTotal heating season savings potential: %.1f PLN (%.1f%% of %.1f PLN actual)\n",
            season_total, season_total / season_actual * 100, season_actual))
cat(sprintf("Average daily savings: %.2f PLN\n", mean(daily_savings$savings_adj)))

# =============================================
# Chart 1: Daily savings potential time series
# =============================================

p1 <- daily_savings |>
  ggplot(aes(x = date, y = savings_adj, color = month)) +
  geom_point(alpha = 0.5, size = 1.2) +
  geom_smooth(aes(group = 1), method = "loess", span = 0.3,
              color = COLORS$heat_pump, linewidth = 1, se = FALSE) +
  scale_color_brewer(palette = "Set3", name = "Month") +
  scale_y_continuous(labels = label_number(suffix = " PLN")) +
  scale_x_date(date_breaks = "1 month", date_labels = "%b %Y") +
  labs(
    title = "Daily Pre-Charging Savings Potential",
    subtitle = sprintf("Heating season (outdoor mean < 10\u00b0C) | \u03c4 = %.0fh thermal mass | Total: %.0f PLN", TAU_HOURS, season_total),
    x = NULL,
    y = "Daily savings (PLN)"
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

save_plot(p1, "49_daily_savings.png")

# =============================================
# Chart 2: Optimal pre-charge hours heatmap
# =============================================

# For each hour in heating season, count how often it's in the 6 cheapest by effective_cost
cheapest_hours <- hourly_heating |>
  group_by(date) |>
  mutate(rank = rank(effective_cost, ties.method = "first")) |>
  ungroup() |>
  filter(rank <= 6) |>
  mutate(month_num = month(hour_bucket)) |>
  count(hour, month_num) |>
  # Normalize: fraction of days in that month where this hour is in cheapest 6
  left_join(
    daily_savings |> mutate(month_num = month(date)) |> count(month_num, name = "total_days"),
    by = "month_num"
  ) |>
  mutate(
    fraction = n / total_days,
    month_label = month(month_num, label = TRUE)
  )

# Complete the grid for all hour x month combinations
complete_grid <- expand_grid(
  hour = 0:23,
  month_num = unique(cheapest_hours$month_num)
) |>
  left_join(cheapest_hours, by = c("hour", "month_num")) |>
  mutate(
    fraction = replace_na(fraction, 0),
    month_label = month(month_num, label = TRUE)
  )

p2 <- complete_grid |>
  ggplot(aes(x = hour, y = fct_rev(month_label), fill = fraction)) +
  geom_tile(color = "white", linewidth = 0.3) +
  scale_fill_gradient(
    low = "white",
    high = COLORS$charge,
    name = "Fraction of\ndays optimal",
    labels = label_percent()
  ) +
  scale_x_continuous(breaks = 0:23, expand = c(0, 0)) +
  labs(
    title = "Optimal Pre-Charge Hours",
    subtitle = "How often each hour is among the 6 cheapest (price/COP) during heating season",
    x = "Hour of day",
    y = NULL
  ) +
  theme_energy() +
  theme(
    panel.grid = element_blank(),
    axis.ticks = element_blank()
  )

save_plot(p2, "49_optimal_hours_heatmap.png")

# =============================================
# Chart 3: Cumulative savings
# =============================================

cumulative <- daily_savings |>
  arrange(date) |>
  mutate(
    cum_savings = cumsum(savings_adj),
    yr_month = floor_date(date, "month")
  )

# Monthly annotations at end of each month
month_labels <- cumulative |>
  group_by(yr_month) |>
  filter(date == max(date)) |>
  ungroup() |>
  left_join(
    monthly_summary |> select(yr_month, total_savings),
    by = "yr_month"
  ) |>
  mutate(label = sprintf("+%.0f", total_savings))

p3 <- cumulative |>
  ggplot(aes(x = date, y = cum_savings)) +
  geom_area(fill = COLORS$export, alpha = 0.3) +
  geom_line(color = COLORS$export, linewidth = 1) +
  geom_point(data = month_labels, aes(x = date, y = cum_savings),
             color = COLORS$export, size = 3) +
  geom_text(data = month_labels,
            aes(x = date, y = cum_savings, label = label),
            vjust = -1.2, hjust = 0.5, size = 3.2, color = COLORS$muted) +
  scale_y_continuous(labels = label_number(suffix = " PLN")) +
  scale_x_date(date_breaks = "1 month", date_labels = "%b %Y") +
  labs(
    title = "Cumulative Pre-Charging Savings",
    subtitle = sprintf("Running total over heating season | %.0f PLN total (%.1f%% of heating cost)",
                        season_total, season_total / season_actual * 100),
    x = NULL,
    y = "Cumulative savings (PLN)"
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

save_plot(p3, "49_cumulative_savings.png")

cat("\nDone. Plots saved to docs/analysis/\n")
