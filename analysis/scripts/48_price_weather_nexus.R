#!/usr/bin/env Rscript
# 48: Price-Weather Correlation Nexus
# How do wind, solar radiation, temperature, and cloud cover relate to spot prices?

source("analysis/helpers/load_data.R")

# --- Data ---
weather <- load_weather()

pw <- spot_prices |>
  inner_join(weather, by = "hour_bucket") |>
  mutate(
    month = month(hour_bucket),
    year = year(hour_bucket),
    hour = hour(hour_bucket),
    season = case_when(
      month %in% c(12, 1, 2) ~ "Winter",
      month %in% c(3, 4, 5) ~ "Spring",
      month %in% c(6, 7, 8) ~ "Summer",
      month %in% c(9, 10, 11) ~ "Autumn"
    ),
    season = factor(season, levels = c("Winter", "Spring", "Summer", "Autumn"))
  )

cat("\n=== Price-Weather Overlap Period ===\n")
cat(sprintf("  From: %s\n", min(pw$hour_bucket)))
cat(sprintf("  To:   %s\n", max(pw$hour_bucket)))
cat(sprintf("  Rows: %s\n", format(nrow(pw), big.mark = ",")))

# --- Console: Correlation matrix by season ---
cat("\n=== Correlation: Price vs Weather (by season) ===\n")
pw |>
  group_by(season) |>
  summarise(
    wind = cor(price, wind_speed, use = "complete.obs"),
    radiation = cor(price, total_rad, use = "complete.obs"),
    temperature = cor(price, outdoor_temp, use = "complete.obs"),
    cloud = cor(price, cloud_cover, use = "complete.obs"),
    .groups = "drop"
  ) |>
  print()

cat("\n=== Overall Correlation ===\n")
cor_vars <- pw |> select(price, wind_speed, total_rad, outdoor_temp, cloud_cover) |> drop_na()
cat(sprintf("  Wind:        r = %.3f\n", cor(cor_vars$price, cor_vars$wind_speed)))
cat(sprintf("  Radiation:   r = %.3f\n", cor(cor_vars$price, cor_vars$total_rad)))
cat(sprintf("  Temperature: r = %.3f\n", cor(cor_vars$price, cor_vars$outdoor_temp)))
cat(sprintf("  Cloud:       r = %.3f\n", cor(cor_vars$price, cor_vars$cloud_cover)))


# --- Chart 1: Price vs Wind Speed, faceted by season ---
p1 <- ggplot(pw, aes(x = wind_speed, y = price)) +
  geom_point(alpha = 0.1, size = 0.5, color = COLORS$charge) +
  geom_smooth(method = "loess", se = FALSE, color = COLORS$import, linewidth = 1) +
  facet_wrap(~season) +
  labs(
    title = "Spot Price vs Wind Speed",
    subtitle = "Higher wind tends to suppress prices (merit order effect)",
    x = "Wind speed (m/s)",
    y = "Price (PLN/kWh)"
  ) +
  theme_energy()

save_plot(p1, "48_price_vs_wind.png")


# --- Chart 2: Price vs Solar Radiation (daytime only), faceted by season ---
pw_day <- pw |>
  filter(hour >= 8, hour <= 17)

p2 <- ggplot(pw_day, aes(x = total_rad, y = price)) +
  geom_point(alpha = 0.1, size = 0.5, color = COLORS$pv) +
  geom_smooth(method = "loess", se = FALSE, color = COLORS$import, linewidth = 1) +
  facet_wrap(~season) +
  labs(
    title = "Spot Price vs Solar Radiation (Daytime 8-17h)",
    subtitle = "Solar surplus pushes midday prices down, especially in summer",
    x = expression("Total radiation (W/m"^2 * ")"),
    y = "Price (PLN/kWh)"
  ) +
  theme_energy()

save_plot(p2, "48_price_vs_solar.png")


# --- Chart 3: Cheap Hour Weather Profile ---
quantiles <- quantile(pw$price, probs = c(0.10, 0.40, 0.60, 0.90), na.rm = TRUE)

pw_classified <- pw |>
  mutate(
    price_class = case_when(
      price < quantiles[1] ~ "Cheap (<P10)",
      price >= quantiles[2] & price <= quantiles[3] ~ "Normal (P40-P60)",
      price > quantiles[4] ~ "Expensive (>P90)",
      TRUE ~ NA_character_
    )
  ) |>
  filter(!is.na(price_class)) |>
  mutate(price_class = factor(
    price_class,
    levels = c("Cheap (<P10)", "Normal (P40-P60)", "Expensive (>P90)")
  ))

profile <- pw_classified |>
  group_by(price_class) |>
  summarise(
    `Wind (m/s)` = mean(wind_speed, na.rm = TRUE),
    `Radiation (W/m2)` = mean(total_rad, na.rm = TRUE) / 100, # scale for display
    `Temperature (C)` = mean(outdoor_temp, na.rm = TRUE),
    .groups = "drop"
  ) |>
  pivot_longer(-price_class, names_to = "variable", values_to = "value")

cat("\n=== Weather Profile by Price Class ===\n")
pw_classified |>
  group_by(price_class) |>
  summarise(
    n = n(),
    mean_price = mean(price),
    mean_wind = mean(wind_speed, na.rm = TRUE),
    mean_radiation = mean(total_rad, na.rm = TRUE),
    mean_temp = mean(outdoor_temp, na.rm = TRUE),
    mean_cloud = mean(cloud_cover, na.rm = TRUE),
    .groups = "drop"
  ) |>
  print()

class_colors <- c(
  "Cheap (<P10)" = COLORS$export,
  "Normal (P40-P60)" = COLORS$muted,
  "Expensive (>P90)" = COLORS$import
)

p3 <- ggplot(profile, aes(x = variable, y = value, fill = price_class)) +
  geom_col(position = position_dodge(width = 0.8), width = 0.7) +
  scale_fill_manual(values = class_colors) +
  labs(
    title = "Weather Profile of Cheap vs Expensive Hours",
    subtitle = "Mean weather conditions when prices are low, normal, or high (radiation scaled /100)",
    x = NULL,
    y = "Mean value",
    fill = "Price class"
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p3, "48_cheap_weather_profile.png")


# --- Chart 4: Year-over-year correlation trend ---
annual_cor <- pw |>
  group_by(year) |>
  summarise(
    Wind = cor(price, wind_speed, use = "complete.obs"),
    Radiation = cor(price, total_rad, use = "complete.obs"),
    .groups = "drop"
  ) |>
  pivot_longer(-year, names_to = "variable", values_to = "correlation")

cat("\n=== Annual Correlation Trend ===\n")
annual_cor |>
  pivot_wider(names_from = variable, values_from = correlation) |>
  print()

p4 <- ggplot(annual_cor, aes(x = year, y = correlation, color = variable)) +
  geom_line(linewidth = 1) +
  geom_point(size = 3) +
  geom_hline(yintercept = 0, linetype = "dashed", color = COLORS$muted) +
  scale_color_manual(values = c(
    "Wind" = COLORS$charge,
    "Radiation" = COLORS$pv
  )) +
  scale_x_continuous(breaks = unique(annual_cor$year)) +
  labs(
    title = "Price-Weather Correlation Over Time",
    subtitle = "Growing negative correlation signals increasing renewable impact on prices",
    x = "Year",
    y = "Pearson correlation with spot price",
    color = NULL
  ) +
  theme_energy() +
  theme(legend.position = "bottom")

save_plot(p4, "48_correlation_trend.png")

cat("\nDone. Saved 4 charts to docs/analysis/\n")
