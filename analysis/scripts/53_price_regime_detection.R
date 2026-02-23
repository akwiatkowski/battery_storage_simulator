source("analysis/helpers/load_data.R")

library(tidyverse)

# ---------------------------------------------------------------------------
# Prepare daily 24h price profiles
# ---------------------------------------------------------------------------

daily_profiles <- spot_prices |>
  mutate(date = as.Date(hour_bucket)) |>
  mutate(hour = as.integer(format(hour_bucket, "%H"))) |>
  group_by(date) |>
  filter(n() == 24) |>
  mutate(daily_mean = mean(price, na.rm = TRUE)) |>
  filter(daily_mean > 0) |>
  mutate(norm_price = price / daily_mean) |>
  ungroup()

# Pivot to wide: one row per day, 24 hour columns
wide_profiles <- daily_profiles |>
  select(date, hour, norm_price) |>
  pivot_wider(names_from = hour, values_from = norm_price, names_prefix = "h") |>
  drop_na()

hour_cols <- paste0("h", 0:23)
profile_matrix <- wide_profiles |> select(all_of(hour_cols)) |> as.matrix()

# ---------------------------------------------------------------------------
# K-means clustering (k=4)
# ---------------------------------------------------------------------------

set.seed(42)
km <- kmeans(profile_matrix, centers = 4, nstart = 25, iter.max = 50)

wide_profiles$cluster <- km$cluster

# ---------------------------------------------------------------------------
# Label regimes by shape analysis
# ---------------------------------------------------------------------------

centers_df <- as_tibble(km$centers, .name_repair = "minimal") |>
  mutate(cluster = row_number()) |>
  pivot_longer(cols = all_of(hour_cols), names_to = "hour_col", values_to = "norm_price") |>
  mutate(hour = as.integer(str_remove(hour_col, "h")))

# Characterize each cluster by when its peak occurs
cluster_labels <- centers_df |>
  group_by(cluster) |>
  summarise(
    peak_hour = hour[which.max(norm_price)],
    trough_hour = hour[which.min(norm_price)],
    morning_avg = mean(norm_price[hour >= 6 & hour <= 10]),
    midday_avg = mean(norm_price[hour >= 11 & hour <= 14]),
    evening_avg = mean(norm_price[hour >= 17 & hour <= 21]),
    night_avg = mean(norm_price[hour <= 5 | hour >= 22]),
    spread = max(norm_price) - min(norm_price),
    .groups = "drop"
  ) |>
  mutate(
    label = case_when(
      midday_avg < 0.85 & evening_avg > 1.1 ~ "Duck Curve",
      peak_hour >= 6 & peak_hour <= 10 ~ "Morning Peak",
      peak_hour >= 17 & peak_hour <= 21 ~ "Evening Peak",
      spread < 0.3 ~ "Flat",
      TRUE ~ paste0("Peak h", peak_hour)
    )
  )

# Resolve duplicate labels by appending distinguishing info
label_counts <- table(cluster_labels$label)
dupes <- names(label_counts[label_counts > 1])
if (length(dupes) > 0) {
  cluster_labels <- cluster_labels |>
    group_by(label) |>
    mutate(label = if (n() > 1) paste0(label, " (", round(spread, 2), ")") else label) |>
    ungroup()
}

# Map labels back
regime_map <- setNames(cluster_labels$label, cluster_labels$cluster)
wide_profiles$regime <- regime_map[as.character(wide_profiles$cluster)]

# Assign colors to regimes (sorted by cluster number for consistency)
regime_order <- cluster_labels |> arrange(cluster) |> pull(label)
regime_colors <- setNames(
  c(COLORS$charge, COLORS$import, COLORS$pv, COLORS$export),
  regime_order
)

# ---------------------------------------------------------------------------
# Console output
# ---------------------------------------------------------------------------

cat("\n=== Regime Cluster Centers (normalized to daily mean) ===\n")
for (i in seq_len(nrow(km$centers))) {
  cat(sprintf("\nCluster %d (%s) - %d days:\n", i, regime_map[as.character(i)], km$size[i]))
  cat(sprintf("  Hours 0-23: %s\n",
    paste(round(km$centers[i, ], 2), collapse = ", ")))
}

cat("\n=== Regime Sizes ===\n")
regime_sizes <- wide_profiles |>
  count(regime) |>
  mutate(pct = round(100 * n / sum(n), 1))
print(as.data.frame(regime_sizes))

cat("\n=== Year-by-Year Regime Frequency (%) ===\n")
year_freq <- wide_profiles |>
  mutate(year = year(date)) |>
  count(year, regime) |>
  group_by(year) |>
  mutate(pct = round(100 * n / sum(n), 1)) |>
  select(-n) |>
  pivot_wider(names_from = regime, values_from = pct, values_fill = 0)
print(as.data.frame(year_freq))

# ---------------------------------------------------------------------------
# Chart 1: Regime profiles (24h lines per cluster)
# ---------------------------------------------------------------------------

profile_plot_data <- centers_df |>
  left_join(cluster_labels |> select(cluster, label), by = "cluster")

regime_annotations <- wide_profiles |>
  count(regime) |>
  mutate(pct = round(100 * n / sum(n), 1)) |>
  mutate(annotation = paste0(regime, "\n(n=", format(n, big.mark = ","), ", ", pct, "%)"))

profile_plot_data <- profile_plot_data |>
  left_join(regime_annotations |> select(regime, annotation), by = c("label" = "regime"))

p1 <- ggplot(profile_plot_data, aes(x = hour, y = norm_price, color = label)) +
  geom_line(linewidth = 1.2) +
  geom_hline(yintercept = 1, linetype = "dashed", color = COLORS$muted, linewidth = 0.4) +
  scale_x_continuous(breaks = seq(0, 23, 3), expand = expansion(mult = 0.02)) +
  scale_color_manual(values = regime_colors) +
  labs(
    title = "Spot Price Regime Profiles",
    subtitle = "Daily price shape normalized to daily mean (k-means, k=4)",
    x = "Hour of Day",
    y = "Price / Daily Mean",
    color = "Regime"
  ) +
  annotate(
    "label",
    x = rep(20, nrow(regime_annotations)),
    y = seq(max(profile_plot_data$norm_price), by = -0.12, length.out = nrow(regime_annotations)),
    label = regime_annotations$annotation,
    hjust = 1, size = 3, fill = "white"
  ) +
  theme_energy()

save_plot(p1, "53_regime_profiles.png")

# ---------------------------------------------------------------------------
# Chart 2: Regime calendar (GitHub-style heatmap)
# ---------------------------------------------------------------------------

calendar_data <- wide_profiles |>
  mutate(
    year = year(date),
    wday = wday(date, week_start = 1),  # Monday = 1
    week = isoweek(date),
    regime = factor(regime, levels = regime_order)
  )

# Fix year boundary: use isoyear for correct week alignment
calendar_data <- calendar_data |>
  mutate(isoyear = isoyear(date))

wday_labels <- c("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

p2 <- ggplot(calendar_data, aes(x = week, y = factor(wday, levels = 7:1, labels = rev(wday_labels)), fill = regime)) +
  geom_tile(color = "white", linewidth = 0.3) +
  facet_wrap(~isoyear, ncol = 1, scales = "free_x") +
  scale_fill_manual(values = regime_colors) +
  scale_x_continuous(breaks = c(1, 10, 20, 30, 40, 50), expand = expansion(mult = 0.01)) +
  labs(
    title = "Daily Price Regime Calendar",
    subtitle = "Each tile is one day, colored by detected regime",
    x = "Week of Year",
    y = NULL,
    fill = "Regime"
  ) +
  theme_energy() +
  theme(
    panel.grid = element_blank(),
    strip.text = element_text(size = 10, hjust = 0)
  )

save_plot(p2, "53_regime_calendar.png", height = 10)

# ---------------------------------------------------------------------------
# Chart 3: Regime frequency by year (stacked bar)
# ---------------------------------------------------------------------------

freq_data <- wide_profiles |>
  mutate(year = factor(year(date))) |>
  count(year, regime) |>
  group_by(year) |>
  mutate(pct = 100 * n / sum(n)) |>
  ungroup() |>
  mutate(regime = factor(regime, levels = regime_order))

p3 <- ggplot(freq_data, aes(x = year, y = pct, fill = regime)) +
  geom_col(position = "stack", width = 0.7) +
  geom_text(
    aes(label = ifelse(pct >= 5, paste0(round(pct), "%"), "")),
    position = position_stack(vjust = 0.5),
    size = 3, color = "white", fontface = "bold"
  ) +
  scale_fill_manual(values = regime_colors) +
  scale_y_continuous(labels = scales::percent_format(scale = 1), expand = expansion(mult = c(0, 0.02))) +
  labs(
    title = "Price Regime Frequency by Year",
    subtitle = "Share of days in each regime -- tracking the renewable transition",
    x = NULL,
    y = "Share of Days",
    fill = "Regime"
  ) +
  theme_energy() +
  theme(panel.grid.major.x = element_blank())

save_plot(p3, "53_regime_frequency.png")

cat("\nDone. Saved 53_regime_profiles.png, 53_regime_calendar.png, 53_regime_frequency.png\n")
