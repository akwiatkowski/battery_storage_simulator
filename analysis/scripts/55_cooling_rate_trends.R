###############################################################################
# 55 — Seasonal Thermal Model Variation
#
# Does the building's thermal time constant (tau) change by season?
# Fits exponential decay to HP-off cooling periods across all room sensors,
# then checks for monthly trends, wind effects, and solar residuals.
###############################################################################

source("analysis/helpers/load_data.R")

library(tidyverse)

# --- Known thermal parameters ------------------------------------------------
TAU_REF       <- 145.7   # hours
HEAT_LOSS_REF <- 57.3    # W/°C
THERMAL_MASS  <- 8.35    # kWh/°C

# --- Load data ----------------------------------------------------------------
room_sensors <- list(

  living   = load_stats_sensor(NETATMO_LIVING_TEMP),
  kitchen  = load_stats_sensor(TEMP_KITCHEN),
  office1  = load_stats_sensor(TEMP_OFFICE1),
  office2  = load_stats_sensor(TEMP_OFFICE2),
  bedroom1 = load_stats_sensor(TEMP_BEDROOM1),
  bedroom2 = load_stats_sensor(TEMP_BEDROOM2),
  bathroom = load_stats_sensor(TEMP_BATHROOM)
)

hp_power <- load_stats_sensor(HP_HEAT_POWER)
weather  <- load_weather()

# --- Compute house average temperature per hour -------------------------------
room_df <- room_sensors |>
  imap_dfr(\(df, name) df |> select(hour_bucket, avg) |> rename(temp = avg) |> mutate(sensor = name)) |>
  group_by(hour_bucket) |>
  summarise(indoor_temp = mean(temp, na.rm = TRUE), .groups = "drop") |>
  filter(!is.na(indoor_temp))

# --- Merge HP power and weather -----------------------------------------------
merged <- room_df |>
  inner_join(
    hp_power |> select(hour_bucket, hp_avg = avg),
    by = "hour_bucket"
  ) |>
  inner_join(
    weather |> select(hour_bucket, outdoor_temp, wind_speed, total_rad),
    by = "hour_bucket"
  ) |>
  arrange(hour_bucket)

# --- Identify HP-off periods (consecutive hours with avg < 50W) ---------------
merged <- merged |>
  mutate(hp_off = hp_avg < 50)

# Run-length encoding to find consecutive HP-off stretches
rle_off <- rle(merged$hp_off)
rle_end <- cumsum(rle_off$lengths)
rle_start <- rle_end - rle_off$lengths + 1

periods <- tibble(
  is_off   = rle_off$values,
  length   = rle_off$lengths,
  row_start = rle_start,
  row_end   = rle_end
) |>
  filter(is_off, length >= 4)

# --- Extract tau for each cooling period --------------------------------------
fit_cooling <- function(row_start, row_end, data) {
  chunk <- data[row_start:row_end, ]

  t_start    <- chunk$indoor_temp[1]
  t_end      <- chunk$indoor_temp[nrow(chunk)]
  t_outdoor  <- mean(chunk$outdoor_temp, na.rm = TRUE)
  duration_h <- as.numeric(difftime(chunk$hour_bucket[nrow(chunk)],
                                    chunk$hour_bucket[1], units = "hours"))
  wind_mean  <- mean(chunk$wind_speed, na.rm = TRUE)
  rad_mean   <- mean(chunk$total_rad, na.rm = TRUE)
  start_time <- chunk$hour_bucket[1]

  delta_start <- t_start - t_outdoor
  delta_end   <- t_end - t_outdoor

  # Guard: need meaningful temperature difference and actual cooling

  if (is.na(delta_start) || is.na(delta_end) ||
      delta_start < 3 || delta_end <= 0 || duration_h < 4) {
    return(NULL)
  }

  ratio <- delta_end / delta_start
  if (ratio <= 0 || ratio >= 1) return(NULL)


  tau <- -duration_h / log(ratio)

  tibble(
    start_time  = start_time,
    month       = month(start_time),
    t_start     = t_start,
    t_end       = t_end,
    t_outdoor   = t_outdoor,
    duration_h  = duration_h,
    wind_mean   = wind_mean,
    rad_mean    = rad_mean,
    tau         = tau,
    delta_start = delta_start,
    delta_end   = delta_end
  )
}

cooling_periods <- map2_dfr(
  periods$row_start, periods$row_end,
  \(s, e) fit_cooling(s, e, merged)
)

# --- Filter physically reasonable tau values ----------------------------------
cooling_periods <- cooling_periods |>
  filter(tau > 20, tau < 500)

# Derived quantities
cooling_periods <- cooling_periods |>
  mutate(
    heat_loss_eff = THERMAL_MASS * 1000 / tau,  # W/°C
    actual_rate   = (t_start - t_end) / duration_h,  # °C/h actual cooling
    predicted_rate = delta_start * (1 - exp(-duration_h / TAU_REF)) / duration_h,
    residual      = actual_rate - predicted_rate
  )

# Heating season only (Oct-Mar)
heating_season <- cooling_periods |>
  filter(month %in% c(10, 11, 12, 1, 2, 3)) |>
  mutate(month_label = factor(month, levels = c(10, 11, 12, 1, 2, 3),
                              labels = c("Oct", "Nov", "Dec", "Jan", "Feb", "Mar")))

cat("\n=== Cooling Rate Trend Analysis ===\n\n")
cat(sprintf("Total cooling periods found: %d\n", nrow(cooling_periods)))
cat(sprintf("Heating season periods: %d\n", nrow(heating_season)))
cat(sprintf("Overall median tau: %.1f h (reference: %.1f h)\n",
            median(cooling_periods$tau), TAU_REF))

# --- Console: median tau per month --------------------------------------------
cat("\nMedian tau by month (heating season):\n")
monthly_summary <- heating_season |>
  group_by(month_label) |>
  summarise(
    n        = n(),
    median_tau = median(tau),
    q25_tau    = quantile(tau, 0.25),
    q75_tau    = quantile(tau, 0.75),
    .groups    = "drop"
  )
print(as.data.frame(monthly_summary), row.names = FALSE)

tau_range <- max(monthly_summary$median_tau) - min(monthly_summary$median_tau)
tau_pct   <- tau_range / median(cooling_periods$tau) * 100
cat(sprintf("\nMonthly median tau range: %.1f h (%.0f%% of overall median)\n", tau_range, tau_pct))
if (tau_pct > 20) {
  cat(">> Significant seasonal variation — single-parameter model hides seasonal effects\n")
} else {
  cat(">> Modest variation — single tau is a reasonable approximation\n")
}

# Correlations
cat(sprintf("\nCorrelation tau vs wind speed: %.3f\n",
            cor(cooling_periods$tau, cooling_periods$wind_mean, use = "complete.obs")))
cat(sprintf("Correlation tau vs solar radiation: %.3f\n",
            cor(cooling_periods$tau, cooling_periods$rad_mean, use = "complete.obs")))

# =============================================================================
# Chart 1: Tau by month (boxplot)
# =============================================================================
p1 <- ggplot(heating_season, aes(x = month_label, y = tau)) +
  geom_boxplot(fill = COLORS$charge, alpha = 0.6, outlier.alpha = 0.3) +
  geom_hline(yintercept = TAU_REF, linetype = "dashed", color = COLORS$heat_pump, linewidth = 0.8) +
  annotate("text", x = 0.7, y = TAU_REF + 8, label = sprintf("ref = %.0fh", TAU_REF),
           color = COLORS$heat_pump, hjust = 0, size = 3.5) +
  labs(
    title = "Thermal Time Constant by Month",
    subtitle = "Fitted tau from HP-off cooling periods (heating season)",
    x = NULL,
    y = "Tau (hours)"
  ) +
  theme_energy()

save_plot(p1, "55_tau_by_month.png")

# =============================================================================
# Chart 2: Effective heat loss by month
# =============================================================================
p2 <- ggplot(heating_season, aes(x = month_label, y = heat_loss_eff)) +
  geom_boxplot(fill = COLORS$discharge, alpha = 0.6, outlier.alpha = 0.3) +
  geom_hline(yintercept = HEAT_LOSS_REF, linetype = "dashed", color = COLORS$heat_pump, linewidth = 0.8) +
  annotate("text", x = 0.7, y = HEAT_LOSS_REF + 2, label = sprintf("ref = %.1f W/°C", HEAT_LOSS_REF),
           color = COLORS$heat_pump, hjust = 0, size = 3.5) +
  labs(
    title = "Effective Heat Loss Rate by Month",
    subtitle = sprintf("thermal_mass (%.2f kWh/°C) / tau  |  heating season", THERMAL_MASS),
    x = NULL,
    y = "Heat loss (W/°C)"
  ) +
  theme_energy()

save_plot(p2, "55_heat_loss_by_month.png")

# =============================================================================
# Chart 3: Tau vs wind speed
# =============================================================================
p3 <- ggplot(cooling_periods, aes(x = wind_mean, y = tau)) +
  geom_point(alpha = 0.25, color = COLORS$muted, size = 1.5) +
  geom_smooth(method = "loess", se = TRUE, color = COLORS$import, fill = COLORS$import, alpha = 0.15) +
  geom_hline(yintercept = TAU_REF, linetype = "dashed", color = COLORS$heat_pump, linewidth = 0.6) +
  labs(
    title = "Thermal Tau vs Wind Speed",
    subtitle = "Higher wind should lower tau if infiltration matters",
    x = "Mean wind speed during cooling (m/s)",
    y = "Tau (hours)"
  ) +
  theme_energy()

save_plot(p3, "55_tau_vs_wind.png")

# =============================================================================
# Chart 4: Residual vs solar radiation
# =============================================================================
p4 <- ggplot(cooling_periods, aes(x = rad_mean, y = residual)) +
  geom_point(alpha = 0.25, color = COLORS$muted, size = 1.5) +
  geom_smooth(method = "loess", se = TRUE, color = COLORS$pv, fill = COLORS$pv, alpha = 0.15) +
  geom_hline(yintercept = 0, linetype = "dashed", color = COLORS$heat_pump, linewidth = 0.6) +
  labs(
    title = "Cooling Rate Residual vs Solar Radiation",
    subtitle = sprintf("Residual = actual - predicted (fixed tau = %.0fh)  |  positive = cooled faster", TAU_REF),
    x = "Mean solar radiation during period (W/m2)",
    y = "Cooling rate residual (°C/h)"
  ) +
  theme_energy()

save_plot(p4, "55_residual_analysis.png")

cat("\nDone. Saved 4 plots to docs/analysis/\n")
