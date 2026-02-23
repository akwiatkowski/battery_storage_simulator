source("analysis/helpers/load_data.R")

# --- Load data ---
pv <- load_stats_sensor(PV_SENSOR)
weather <- load_weather()

kWp <- 4.44

# --- Merge PV + weather, filter daytime with production ---
df <- pv |>
  inner_join(weather, by = "hour_bucket") |>
  mutate(
    pv_w = avg,  # PV power in W (positive = producing)
    year = factor(year(hour_bucket)),
    month = month(hour_bucket),
    month_label = month(hour_bucket, label = TRUE)
  ) |>
  filter(pv_w > 0, total_rad > 50)

# --- Monthly aggregation ---
monthly <- df |>
  group_by(year, month, month_label) |>
  summarise(
    pv_kwh = sum(pv_w, na.rm = TRUE) / 1000,
    ghi_kwh_m2 = sum(total_rad, na.rm = TRUE) / 1000,
    n_hours = n(),
    .groups = "drop"
  ) |>
  mutate(
    normalized_output = pv_kwh / ghi_kwh_m2,       # kWh per kWh/m2 of GHI
    pr = (pv_kwh / kWp) / ghi_kwh_m2,              # performance ratio
    year_month = make_date(as.integer(as.character(year)), month, 1)
  )

# --- Identify overlapping months (appear in 2+ years) ---
overlapping <- monthly |>
  group_by(month) |>
  filter(n_distinct(year) >= 2) |>
  ungroup()

# --- Console output ---
cat("\n=== Monthly Performance Ratio ===\n")
monthly |>
  arrange(year_month) |>
  mutate(across(c(pv_kwh, ghi_kwh_m2, normalized_output, pr), \(x) round(x, 3))) |>
  print(n = 50)

cat("\n=== Year-over-Year Comparison (overlapping months) ===\n")
overlapping |>
  select(year, month_label, pv_kwh, ghi_kwh_m2, pr) |>
  arrange(month_label, year) |>
  mutate(across(c(pv_kwh, ghi_kwh_m2, pr), \(x) round(x, 3))) |>
  print(n = 50)

# --- Chart 1: Monthly normalized output (side-by-side bars) ---
p1 <- overlapping |>
  ggplot(aes(x = month_label, y = normalized_output, fill = year)) +
  geom_col(position = position_dodge(width = 0.7), width = 0.6) +
  scale_fill_manual(values = c("2024" = COLORS$muted, "2025" = COLORS$pv, "2026" = COLORS$charge)) +
  labs(
    title = "PV Normalized Output by Month",
    subtitle = "kWh produced per kWh/m\u00b2 of global horizontal irradiance",
    x = NULL,
    y = "Normalized output (kWh / kWh/m\u00b2)",
    fill = "Year"
  ) +
  theme_energy()

save_plot(p1, "52_monthly_normalized.png")

# --- Chart 2: Performance ratio trend ---
p2 <- monthly |>
  ggplot(aes(x = year_month, y = pr)) +
  geom_point(aes(color = year), size = 3) +
  geom_smooth(method = "loess", se = TRUE, color = COLORS$pv, fill = COLORS$pv, alpha = 0.15) +
  scale_color_manual(values = c("2024" = COLORS$muted, "2025" = COLORS$pv, "2026" = COLORS$charge)) +
  scale_x_date(date_labels = "%b %Y", date_breaks = "1 month") +
  labs(
    title = "Monthly Performance Ratio Trend",
    subtitle = sprintf("PR = actual kWh / (GHI \u00d7 %.2f kWp) \u2014 higher is better", kWp),
    x = NULL,
    y = "Performance Ratio",
    color = "Year"
  ) +
  theme_energy() +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))

save_plot(p2, "52_performance_ratio.png")

# --- Chart 3: Scatter PV vs irradiance ---
p3 <- df |>
  ggplot(aes(x = total_rad, y = pv_w, color = year)) +
  geom_point(alpha = 0.08, size = 0.5) +
  geom_smooth(method = "lm", se = FALSE, linewidth = 1) +
  scale_color_manual(values = c("2024" = COLORS$muted, "2025" = COLORS$pv, "2026" = COLORS$charge)) +
  labs(
    title = "PV Output vs Global Horizontal Irradiance",
    subtitle = "Regression slope per year \u2014 declining slope indicates degradation",
    x = "GHI (W/m\u00b2)",
    y = "PV output (W)",
    color = "Year"
  ) +
  theme_energy()

save_plot(p3, "52_pv_vs_irradiance.png")

# --- Print regression slopes per year ---
cat("\n=== Regression slopes (PV W per W/m\u00b2 GHI) by year ===\n")
slope_data <- df |>
  group_by(year) |>
  filter(n() >= 10) |>
  summarise(
    slope = coef(lm(pv_w ~ total_rad))[2],
    intercept = coef(lm(pv_w ~ total_rad))[1],
    r_squared = summary(lm(pv_w ~ total_rad))$r.squared,
    n = n(),
    .groups = "drop"
  ) |>
  mutate(across(c(slope, intercept, r_squared), \(x) round(x, 4)))
print(slope_data)
