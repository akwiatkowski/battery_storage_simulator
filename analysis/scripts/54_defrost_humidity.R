source("analysis/helpers/load_data.R")

library(tidyverse)

# --- Load data ---
pipe_temp <- load_stats_sensor(HP_OUTSIDE_PIPE_TEMP)
outdoor_temp <- load_stats_sensor(HP_OUTSIDE_TEMP)
consumption <- load_stats_sensor(HP_CONSUMPTION)
weather <- load_weather()

# --- Prepare and join ---
df <- pipe_temp |>
  select(hour_bucket, pipe_max = max_val) |>
  inner_join(
    outdoor_temp |> select(hour_bucket, outdoor_avg = avg),
    by = "hour_bucket"
  ) |>
  inner_join(
    consumption |> select(hour_bucket, consumption_avg = avg),
    by = "hour_bucket"
  ) |>
  inner_join(
    weather |> select(hour_bucket, humidity, outdoor_temp),
    by = "hour_bucket"
  ) |>
  filter(
    consumption_avg > 0,
    outdoor_temp < 10
  ) |>
  mutate(
    defrost = pipe_max - outdoor_avg > 10,
    temp_band = cut(
      outdoor_temp,
      breaks = c(-Inf, -5, 0, 5, 10),
      labels = c("-10 to -5", "-5 to 0", "0 to 5", "5 to 10"),
      right = TRUE
    ),
    temp_bin_2c = cut(
      outdoor_temp,
      breaks = seq(-12, 10, by = 2),
      right = TRUE
    ),
    humidity_quintile = ntile(humidity, 5),
    humidity_quartile = ntile(humidity, 4),
    humidity_bin_10 = cut(
      humidity,
      breaks = seq(0, 100, by = 10),
      right = TRUE,
      include.lowest = TRUE
    )
  )

# --- Console output ---
cat("=== Defrost Rate by Temp Band and Humidity Quartile ===\n\n")

summary_table <- df |>
  group_by(temp_band, humidity_quartile) |>
  summarise(
    n_hours = n(),
    defrost_hours = sum(defrost),
    defrost_rate = mean(defrost) * 100,
    .groups = "drop"
  )

summary_table |>
  arrange(temp_band, humidity_quartile) |>
  print(n = 50)

cat("\n=== Total Defrost Hours ===\n")
cat(sprintf("Total heating hours (outdoor < 10C, HP running): %d\n", nrow(df)))
cat(sprintf("Total defrost hours: %d (%.1f%%)\n", sum(df$defrost), mean(df$defrost) * 100))

# --- Chart 1: Defrost rate vs humidity by temp band ---
chart1_data <- df |>
  group_by(temp_band, humidity_quintile) |>
  summarise(
    defrost_rate = mean(defrost) * 100,
    n = n(),
    .groups = "drop"
  ) |>
  filter(n >= 5)

# Compute humidity quintile midpoints for labeling
quintile_labels <- df |>
  group_by(humidity_quintile) |>
  summarise(
    mid_humidity = median(humidity),
    .groups = "drop"
  )

chart1_data <- chart1_data |>
  left_join(quintile_labels, by = "humidity_quintile")

p1 <- ggplot(chart1_data, aes(
  x = mid_humidity,
  y = defrost_rate,
  color = temp_band,
  group = temp_band
)) +
  geom_line(linewidth = 1) +
  geom_point(size = 3) +
  scale_color_manual(
    values = c(
      "-10 to -5" = COLORS$charge,
      "-5 to 0"   = COLORS$export,
      "0 to 5"    = COLORS$pv,
      "5 to 10"   = COLORS$heat_pump
    )
  ) +
  labs(
    title = "Defrost Rate vs Humidity by Temperature Band",
    subtitle = "Higher humidity expected to increase defrost frequency at same temperature",
    x = "Humidity (quintile median, %)",
    y = "Defrost Rate (%)",
    color = "Temp Band (C)"
  ) +
  theme_energy()

save_plot(p1, "54_defrost_vs_humidity.png")

# --- Chart 2: Humidity x Temperature heatmap ---
chart2_data <- df |>
  filter(!is.na(temp_bin_2c), !is.na(humidity_bin_10)) |>
  group_by(temp_bin_2c, humidity_bin_10) |>
  summarise(
    defrost_rate = mean(defrost) * 100,
    n = n(),
    .groups = "drop"
  ) |>
  filter(n >= 3)

p2 <- ggplot(chart2_data, aes(
  x = humidity_bin_10,
  y = temp_bin_2c,
  fill = defrost_rate
)) +
  geom_tile(color = "white", linewidth = 0.5) +
  scale_fill_gradient2(
    low = COLORS$export,
    mid = COLORS$pv,
    high = COLORS$import,
    midpoint = median(chart2_data$defrost_rate, na.rm = TRUE),
    name = "Defrost\nRate (%)"
  ) +
  geom_text(
    aes(label = sprintf("%.0f%%", defrost_rate)),
    size = 2.8,
    color = "grey20"
  ) +
  labs(
    title = "Defrost Rate: Temperature x Humidity",
    subtitle = "2C temperature bins vs 10% humidity bins (heating season, HP running)",
    x = "Humidity (%)",
    y = "Outdoor Temperature (C)"
  ) +
  theme_energy() +
  theme(
    axis.text.x = element_text(angle = 45, hjust = 1),
    panel.grid = element_blank()
  )

save_plot(p2, "54_humidity_temp_heatmap.png")

# --- Chart 3: Energy penalty during defrost vs humidity ---
# Compute mean consumption by temp band and defrost status
baseline_consumption <- df |>
  filter(!defrost) |>
  group_by(temp_band) |>
  summarise(
    baseline_consumption = mean(consumption_avg),
    .groups = "drop"
  )

defrost_penalty <- df |>
  filter(defrost) |>
  left_join(baseline_consumption, by = "temp_band") |>
  mutate(
    energy_penalty = consumption_avg - baseline_consumption,
    humidity_quartile_label = factor(
      humidity_quartile,
      labels = c("Q1\n(driest)", "Q2", "Q3", "Q4\n(wettest)")
    )
  )

p3 <- ggplot(defrost_penalty, aes(
  x = humidity_quartile_label,
  y = energy_penalty,
  fill = humidity_quartile_label
)) +
  geom_boxplot(
    outlier.alpha = 0.3,
    outlier.size = 1
  ) +
  scale_fill_manual(
    values = c(
      COLORS$charge,
      COLORS$export,
      COLORS$pv,
      COLORS$heat_pump
    ),
    guide = "none"
  ) +
  geom_hline(yintercept = 0, linetype = "dashed", color = COLORS$muted) +
  labs(
    title = "Defrost Energy Penalty by Humidity Quartile",
    subtitle = "Consumption during defrost minus baseline at same temperature band",
    x = "Humidity Quartile",
    y = "Energy Penalty (W)"
  ) +
  theme_energy()

save_plot(p3, "54_defrost_energy_penalty.png")

cat("\n=== Energy Penalty Summary by Humidity Quartile ===\n")
defrost_penalty |>
  group_by(humidity_quartile) |>
  summarise(
    n = n(),
    mean_penalty = mean(energy_penalty, na.rm = TRUE),
    median_penalty = median(energy_penalty, na.rm = TRUE),
    .groups = "drop"
  ) |>
  print()

cat("\nDone. Plots saved to docs/analysis/\n")
