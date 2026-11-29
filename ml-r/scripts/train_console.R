# Offline employee IT classifier experiment. Use a separate, non-serving artifact.
source("model.R")
source("dataset.R")
source("experiments.R")

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1L) stop("Usage: Rscript scripts/train_console.R <temporary audit directory>")
folder <- args[[1L]]
data <- read.csv(file.path(folder, "console-prepared.csv"), encoding = "UTF-8")
classes <- sort(unique(data$category))
keys <- as.character(data$group)
folds <- grouped_folds(keys, data$category, 5L, 42L)
hold <- folds == 5L
stopifnot(!any(keys[hold] %in% keys[!hold]))

tokens <- tokenize(data$text[!hold])
labels <- data$category[!hold]
grid <- candidate_grid()
grid <- grid[grid$min_df == 2L, ]
families <- unique(grid$family)
tuned <- setNames(lapply(families, function(family) {
  tune(tokens, labels, folds[!hold], grid[grid$family == family, ], classes)
}), families)

cv <- do.call(rbind, lapply(tuned, function(result) {
  metrics <- summarize_scores(result$scores, labels)
  cbind(result$config, accuracy = metrics$accuracy, macro_f1 = metrics$macro_f1,
        log_loss = metrics$log_loss, brier = metrics$brier)
}))
winner <- cv$family[order(-cv$macro_f1, -cv$accuracy)][[1L]]
best <- tuned[[winner]]
model <- fit_candidate(tokens, labels, best$config, classes)
model$temperature <- fit_temperature(best$scores, labels)

# The frozen test groups never enter fitting, feature selection, or model ranking.
held_tokens <- tokenize(data$text[hold])
held_raw <- score_tokens(model, held_tokens)
held <- summarize_scores(held_raw, data$category[hold], model$temperature)
held_uncalibrated <- summarize_scores(held_raw, data$category[hold])
version <- paste0("console-ai-", winner, "-exp-v1")
artifact <- list(
  experiment_version = version,
  source_revision = "165693849d955c6da4c00bc8be8e541afec0514e",
  license = "MIT",
  config = best$config,
  model = model
)
artifact_path <- file.path(folder, paste0(version, ".rds"))
saveRDS(artifact, artifact_path)
restored <- readRDS(artifact_path)
stopifnot(identical(artifact, restored))
stopifnot(inherits(try(load_model(artifact_path), silent = TRUE), "try-error"))
stopifnot(identical(predict_tokens(model, held_tokens), predict_tokens(restored$model, held_tokens)))

# Projections apply only to diagnostic comparisons, not training or the API.
projection <- c(Network = "Network", Hardware = "Hardware", Software = "Software",
                Account = "Account Access")
scenarios <- read.csv("evaluation/scenarios.csv", encoding = "UTF-8")
scenario_input <- read.csv(file.path(folder, "console-scenarios.csv"), encoding = "UTF-8")
stopifnot(identical(scenarios$id, scenario_input$id))
old_tokens <- tokenize(paste(scenarios$title, scenarios$description))
old_nb <- load_model("models/tfidf-nb-v1.rds")
old_logistic <- load_model("models/tfidf-logreg-v2.rds")
prediction <- predict_tokens(restored$model, tokenize(scenario_input$text))
mapped <- unname(projection[prediction$category])
compatible <- scenarios$expected %in% projection
diagnostic <- data.frame(
  id = scenarios$id, expected = scenarios$expected, compatible,
  source_prediction = prediction$category, projected = mapped,
  confidence = prediction$confidence,
  nb = predict_tokens(old_nb, old_tokens)$category,
  logistic = predict_tokens(old_logistic, old_tokens)$category
)
report <- list(
  source_revision = artifact$source_revision,
  cv = cv,
  selected = winner, experiment_version = version, temperature = model$temperature,
  train_class_counts = table(labels), test_class_counts = table(data$category[hold]),
  split_groups = c(train = length(unique(keys[!hold])), test = length(unique(keys[hold]))),
  heldout_uncalibrated = held_uncalibrated[c("log_loss", "brier", "confident_errors")],
  heldout = held,
  compatible_scenarios = sum(compatible),
  compatible_correct = c(
    console = sum(compatible & !is.na(mapped) & mapped == scenarios$expected),
    nb = sum(compatible & diagnostic$nb == scenarios$expected),
    logistic = sum(compatible & diagnostic$logistic == scenarios$expected)
  ),
  diagnostics = diagnostic,
  artifact = basename(artifact_path)
)
write.csv(diagnostic, "evaluation/console-scenario-predictions.csv", row.names = FALSE)
writeLines(trimws(capture.output(print(report)), which = "right"),
           "evaluation/console-model-results.txt")
print(report)
