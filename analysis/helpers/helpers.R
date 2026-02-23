# ============================================================================
# helpers.R — Reusable computation functions for energy analysis
# ============================================================================
# Extracted from individual scripts to avoid duplication.
# Each function is used by 2+ scripts.
#
# Usage:
#   source("analysis/helpers/helpers.R")
#
# Exports:
#   compute_coverage_curve() — inverter sizing curve (scripts 03, 08)
#   compute_duration_curve() — power duration curve (script 07)
#   compute_clipping()       — clipped energy at each cap (scripts 05, 09)
#   annualize_factor()       — scale partial-year data to annual (script 09)
#   load_weather()           — load & merge Open-Meteo cached CSVs (scripts 44–55)
#   define_heating_seasons() — named list of heating season date ranges (script 44)
#   detect_cold_snaps()      — find consecutive cold periods (script 47)
#   polish_holidays()        — Polish bank holiday dates (script 50)
# ============================================================================

library(tidyverse)

# --- compute_coverage_curve() ------------------------------------------------
# For a vector of power readings, compute what % fall below each cap level.
# Returns a tibble with columns: cap_w, pct_covered.
#
# Args:
#   values — numeric vector of power values (e.g., max_power per hour)
#   levels — numeric vector of cap levels to test (default 500–8000 by 100)
#
# Used by: 03_peak_vs_average.R (inverter sizing), 08_seasonal_inverter.R
compute_coverage_curve <- function(values, levels = seq(500, 8000, by = 100)) {
  # map_dbl loops over each cap level and computes the fraction of values
  # that fall at or below that cap. mean() of a logical vector = proportion TRUE.
  tibble(
    cap_w       = levels,
    pct_covered = map_dbl(levels, ~ mean(values <= .x, na.rm = TRUE) * 100)
  )
}

# --- compute_duration_curve() ------------------------------------------------
# Sort values highest-to-lowest, assign each a rank and percent-of-time.
# Classic power engineering "duration curve" — shows how often a given
# power level is exceeded.
#
# Args:
#   values — numeric vector of power values
#
# Returns: tibble with columns: power, rank, pct_time
#
# Used by: 07_power_duration.R
compute_duration_curve <- function(values) {
  tibble(power = values) |>
    filter(!is.na(power), power > 0) |>
    arrange(desc(power)) |>
    mutate(
      rank     = row_number(),
      pct_time = rank / n() * 100
    )
}

# --- compute_clipping() ------------------------------------------------------
# For each cap level, compute how much energy (Wh) is clipped.
# "Clipping" = the power that exceeds the cap, lost per hour.
#
# Args:
#   peak_values — numeric vector of peak power values (W)
#   levels      — numeric vector of cap levels to evaluate
#
# Returns: tibble with columns: cap_w, total_wh, clipped_wh, pct_lost,
#          hours_clipped, pct_hours_clipped
#
# Used by: 05_export_clipping.R, 09_cost_of_clipping.R
compute_clipping <- function(peak_values, levels = seq(500, 8000, by = 100)) {
  total <- sum(peak_values, na.rm = TRUE)
  n_hours <- sum(!is.na(peak_values))

  # pmax(x - cap, 0) computes the excess above cap for each reading.
  # Since data is hourly, watts ≈ watt-hours per hour bucket.
  map_dfr(levels, function(cap) {
    clipped <- pmax(peak_values - cap, 0)
    tibble(
      cap_w              = cap,
      total_wh           = total,
      clipped_wh         = sum(clipped, na.rm = TRUE),
      pct_lost           = sum(clipped, na.rm = TRUE) / total * 100,
      hours_clipped      = sum(clipped > 0, na.rm = TRUE),
      pct_hours_clipped  = sum(clipped > 0, na.rm = TRUE) / n_hours * 100
    )
  })
}

# --- annualize_factor() ------------------------------------------------------
# Compute a scaling factor to extrapolate partial-year data to a full year.
# If the data spans 200 days, the factor is 365.25 / 200 ≈ 1.83.
#
# Args:
#   timestamps — vector of POSIXct timestamps
#
# Returns: numeric scalar (the multiplication factor)
#
# Used by: 09_cost_of_clipping.R
annualize_factor <- function(timestamps) {
  days_span <- as.numeric(difftime(max(timestamps), min(timestamps), units = "days"))
  if (days_span <= 0) return(1)
  365.25 / days_span
}

# --- load_weather() -----------------------------------------------------------
# Load and merge all Open-Meteo cached weather CSVs from input/weather/.
# Returns a deduplicated, sorted tibble with standard column names.
#
# Used by: scripts 44, 45, 47, 48, 49, 50, 52, 54, 55
load_weather <- function() {
  weather_files <- list.files("input/weather", pattern = "^poznan-.*\\.csv$", full.names = TRUE)
  if (length(weather_files) == 0) {
    warning("No weather files found in input/weather/")
    return(tibble(hour_bucket = as.POSIXct(character())))
  }
  weather_files |>
    map(~ read_csv(.x, show_col_types = FALSE)) |>
    bind_rows() |>
    mutate(hour_bucket = as_datetime(timestamp)) |>
    select(
      hour_bucket,
      outdoor_temp = temperature_2m,
      cloud_cover,
      direct_rad = direct_radiation,
      diffuse_rad = diffuse_radiation,
      wind_speed = wind_speed_10m,
      precipitation,
      humidity = relative_humidity_2m
    ) |>
    distinct(hour_bucket, .keep_all = TRUE) |>
    arrange(hour_bucket) |>
    mutate(total_rad = direct_rad + diffuse_rad)
}

# --- define_heating_seasons() -------------------------------------------------
# Returns a named list of heating season date ranges.
# Each entry: c(start_date, end_date). Add future seasons here.
#
# Used by: script 44
define_heating_seasons <- function() {
  list(
    "2024-25" = c(as.Date("2024-10-01"), as.Date("2025-04-30")),
    "2025-26" = c(as.Date("2025-10-01"), as.Date("2026-04-30"))
  )
}

# --- detect_cold_snaps() ------------------------------------------------------
# Identify periods where outdoor temp stays below a threshold for at least
# min_hours consecutive hours.
#
# Args:
#   df        — tibble with hour_bucket and outdoor_temp columns
#   threshold — temperature threshold in °C (default -5)
#   min_hours — minimum consecutive hours to qualify (default 24)
#
# Returns: tibble with snap_id, start, end, duration_h, min_temp, mean_temp
#
# Used by: script 47
detect_cold_snaps <- function(df, threshold = -5, min_hours = 24) {
  cold <- df |>
    arrange(hour_bucket) |>
    filter(!is.na(outdoor_temp)) |>
    mutate(
      is_cold = outdoor_temp < threshold,
      # detect transitions: new group when is_cold changes
      group = cumsum(c(1, diff(is_cold) != 0))
    ) |>
    filter(is_cold)

  if (nrow(cold) == 0) return(tibble(
    snap_id = integer(), start = as.POSIXct(character()),
    end = as.POSIXct(character()), duration_h = numeric(),
    min_temp = numeric(), mean_temp = numeric()
  ))

  snaps <- cold |>
    group_by(group) |>
    summarize(
      start      = min(hour_bucket),
      end        = max(hour_bucket),
      duration_h = n(),
      min_temp   = min(outdoor_temp, na.rm = TRUE),
      mean_temp  = mean(outdoor_temp, na.rm = TRUE),
      .groups    = "drop"
    ) |>
    filter(duration_h >= min_hours) |>
    mutate(snap_id = row_number()) |>
    select(snap_id, start, end, duration_h, min_temp, mean_temp)

  snaps
}

# --- polish_holidays() --------------------------------------------------------
# Returns a vector of Polish bank holiday dates for given years.
# Fixed-date holidays only (Easter is approximated for 2024-2026).
#
# Used by: script 50
polish_holidays <- function(years = 2024:2026) {
  # Fixed holidays
  fixed <- c("-01-01", "-01-06", "-05-01", "-05-03",
             "-08-15", "-11-01", "-11-11", "-12-25", "-12-26")

  fixed_dates <- unlist(lapply(years, function(y) paste0(y, fixed)))

  # Easter dates (pre-computed for relevant years)
  easter_dates <- c("2024-03-31", "2025-04-20", "2026-04-05")
  easter_mondays <- c("2024-04-01", "2025-04-21", "2026-04-06")
  # Corpus Christi = Easter + 60 days
  corpus_christi <- c("2024-05-30", "2025-06-19", "2026-06-04")

  all_dates <- c(fixed_dates, easter_dates, easter_mondays, corpus_christi)
  as.Date(all_dates[grepl(paste(years, collapse = "|"), all_dates)])
}
