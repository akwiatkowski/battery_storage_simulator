source("analysis/helpers/load_data.R")

library(tidyverse)

# --- Load data ---
hp_heat <- load_stats_sensor(HP_HEAT_POWER)
weather <- load_weather()

# --- Daily aggregation ---
hp_daily <- hp_heat |>
  mutate(date = as.Date(hour_bucket)) |>
  group_by(date) |>
  summarise(heating_kwh = sum(avg, na.rm = TRUE) / 1000, .groups = "drop")

weather_daily <- weather |>
  mutate(date = as.Date(hour_bucket)) |>
  group_by(date) |>
  summarise(temp_mean = mean(outdoor_temp, na.rm = TRUE), .groups = "drop")

daily <- hp_daily |>
  inner_join(weather_daily, by = "date") |>
  mutate(month = month(date, label = TRUE, abbr = TRUE))

# Filter to heating season (Oct-Apr)
daily <- daily |>
  filter(month(date) >= 10 | month(date) <= 4)

# --- Compute HDD with T_base = 15.5 ---
T_BASE <- 15.5

daily <- daily |>
  mutate(hdd = pmax(0, T_BASE - temp_mean))

# --- Linear regression ---
model <- lm(heating_kwh ~ hdd, data = daily)
model_summary <- summary(model)
r_squared <- model_summary$r.squared
slope <- coef(model)[["hdd"]]
intercept <- coef(model)[["(Intercept)"]]

cat("\n=== Heating Degree-Day Regression ===\n")
cat(sprintf("Base temperature: %.1f°C\n", T_BASE))
cat(sprintf("Slope (heat loss coeff): %.2f kWh/HDD\n", slope))
cat(sprintf("Intercept (baseload):    %.2f kWh/day\n", intercept))
cat(sprintf("R²:                      %.4f\n", r_squared))
cat("\nFull model summary:\n")
print(model_summary)

# --- Chart 1: Scatter + regression ---
annotation_label <- sprintf(
  "y = %.2f x + %.2f\nR² = %.3f",
  slope, intercept, r_squared
)

p1 <- ggplot(daily, aes(x = hdd, y = heating_kwh, color = month)) +
  geom_point(alpha = 0.6, size = 1.5) +
  geom_smooth(method = "lm", se = TRUE, color = COLORS$import, linewidth = 0.8) +
  scale_color_brewer(palette = "Set3") +
  annotate(
    "text",
    x = max(daily$hdd) * 0.65,
    y = max(daily$heating_kwh) * 0.95,
    label = annotation_label,
    hjust = 0, size = 3.5, color = COLORS$muted
  ) +
  labs(
    title = "Heating Energy vs Heating Degree-Days",
    subtitle = sprintf("Base temperature %.1f°C — heating season (Oct–Apr)", T_BASE),
    x = "Heating Degree-Days (HDD)",
    y = "Daily Heating Energy (kWh)",
    color = "Month"
  ) +
  theme_energy()

save_plot(p1, "45_hdd_regression.png")

# --- Chart 2: Base temperature sensitivity ---
base_temps <- seq(14, 20, by = 0.5)

sensitivity <- map_dfr(base_temps, function(tb) {
  df <- daily |>
    mutate(hdd_test = pmax(0, tb - temp_mean))
  fit <- lm(heating_kwh ~ hdd_test, data = df)
  tibble(t_base = tb, r_squared = summary(fit)$r.squared)
})

optimal_tb <- sensitivity |> slice_max(r_squared, n = 1)
cat(sprintf(
  "\nOptimal base temperature: %.1f°C (R² = %.4f)\n",
  optimal_tb$t_base, optimal_tb$r_squared
))

p2 <- ggplot(sensitivity, aes(x = t_base, y = r_squared)) +
  geom_line(color = COLORS$charge, linewidth = 0.8) +
  geom_point(color = COLORS$charge, size = 2.5) +
  geom_point(
    data = optimal_tb,
    aes(x = t_base, y = r_squared),
    color = COLORS$import, size = 4
  ) +
  annotate(
    "text",
    x = optimal_tb$t_base + 0.3,
    y = optimal_tb$r_squared,
    label = sprintf("%.1f°C (R²=%.3f)", optimal_tb$t_base, optimal_tb$r_squared),
    hjust = 0, size = 3.5, color = COLORS$muted
  ) +
  labs(
    title = "Base Temperature Sensitivity",
    subtitle = "R² of HDD regression for different base temperatures",
    x = "Base Temperature (°C)",
    y = "R²"
  ) +
  theme_energy()

save_plot(p2, "45_base_temp_sensitivity.png")

# --- Chart 3: Monthly residuals ---
daily <- daily |>
  mutate(residual = residuals(model))

p3 <- ggplot(daily, aes(x = month, y = residual, fill = month)) +
  geom_boxplot(alpha = 0.7, outlier.size = 1, outlier.alpha = 0.5) +
  geom_hline(yintercept = 0, linetype = "dashed", color = COLORS$muted) +
  scale_fill_brewer(palette = "Set3") +
  labs(
    title = "Monthly Residuals from HDD Regression",
    subtitle = sprintf("Base temperature %.1f°C — which months deviate?", T_BASE),
    x = "Month",
    y = "Residual (kWh)"
  ) +
  theme_energy() +
  theme(legend.position = "none")

save_plot(p3, "45_monthly_residuals.png")

cat("\nDone. Saved 3 plots to docs/analysis/\n")
