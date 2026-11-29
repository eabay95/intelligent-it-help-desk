# Offline comparison. No serving artifacts, dataset edits, or application changes.
source("model.R")
source("dataset.R")
source("experiments.R")

source_classes <- c(
  "Access", "Administrative rights", "HR Support", "Hardware",
  "Internal Project", "Miscellaneous", "Purchase", "Storage"
)

evaluate_partition <- function(text, labels, manifest) {
  stopifnot(length(text) == length(labels), all(manifest$source_row %in% seq_along(labels)),
            !anyDuplicated(manifest$source_row), all(manifest$group_id %in% manifest$source_row),
            setequal(manifest$partition, c("train", "validation", "test")),
            all(vapply(split(manifest$partition, manifest$group_id), function(x) length(unique(x)) == 1L,
                       logical(1))))
  rows <- lapply(c("train", "validation", "test"), function(part) {
    manifest$source_row[manifest$partition == part]
  })
  names(rows) <- c("train", "validation", "test")
  stopifnot(all(vapply(rows, function(indices) setequal(labels[indices], source_classes), logical(1))))

  train <- tokenize(text[rows$train])
  validation <- tokenize(text[rows$validation])
  training_labels <- labels[rows$train]
  validation_labels <- labels[rows$validation]
  grid <- candidate_grid()
  # Keep the grid small for the 47,837-row release.
  grid <- grid[!grid$weighted & grid$min_df == 2L, ]
  family_results <- list()
  scores <- vector("list", nrow(grid))
  set.seed(42)
  for (i in seq_len(nrow(grid))) {
    fitted <- fit_candidate(train, training_labels, grid[i, ], source_classes)
    prediction <- score_tokens(fitted, validation)
    scored <- summarize_scores(prediction, validation_labels)
    scores[[i]] <- cbind(grid[i, ], accuracy = scored$accuracy, macro_f1 = scored$macro_f1,
                         hardware_recall = scored$per_category["Hardware", "recall"])
  }
  results <- do.call(rbind, scores)
  rank <- order(-results$macro_f1, -results$accuracy)
  for (i in rank[!duplicated(grid$family[rank])]) {
    family_results[[grid$family[i]]] <- results[i, ]
  }

  winner <- rank[[1L]]
  set.seed(42)
  selected <- fit_candidate(train, training_labels, grid[winner, ], source_classes)
  temperature <- fit_temperature(score_tokens(selected, validation), validation_labels)
  # The held-out partition enters scoring after selection and calibration are frozen.
  final <- score_tokens(selected, tokenize(text[rows$test]))
  list(
    partition_rows = lengths(rows), categories = source_classes,
    validation_grid = results, validation_family_results = do.call(rbind, family_results),
    selected = grid[winner, ], temperature = temperature,
    held_out = summarize_scores(final, labels[rows$test], temperature)
  )
}

self_test <- function() {
  labels <- rep(source_classes, times = 3L)
  phrase <- paste("fixture", paste0("token", seq_along(source_classes)))
  text <- c(paste(phrase, "training"), paste(phrase, "validation"), paste(phrase, "testing"))
  manifest <- data.frame(
    source_row = seq_along(labels), group_id = seq_along(labels),
    partition = rep(c("train", "validation", "test"), each = length(source_classes))
  )
  # Give each training token the document frequency required by the pipeline.
  text <- c(text, paste(phrase, "additional"))
  labels <- c(labels, source_classes)
  extra <- seq_along(source_classes) + nrow(manifest)
  manifest <- rbind(manifest, data.frame(source_row = extra, group_id = extra, partition = "train"))
  result <- evaluate_partition(text, labels, manifest)
  stopifnot(
    identical(unname(result$partition_rows), c(16L, 8L, 8L)),
    setequal(rownames(result$held_out$confusion_matrix), source_classes),
    setequal(result$validation_family_results$family, c("naive_bayes", "logistic", "svm")),
    result$held_out$rows == 8L,
    is.finite(result$held_out$macro_f1)
  )
  changed <- manifest
  changed$group_id[9] <- changed$group_id[1]
  stopifnot(inherits(try(evaluate_partition(text, labels, changed), silent = TRUE), "try-error"))
  cat("Offline eight-label fixture tests passed for Naive Bayes, logistic regression, and SVM.\n")
}

args <- commandArgs(trailingOnly = TRUE)
if (identical(args, "--self-test")) {
  self_test()
} else {
  if (length(args) != 2L) {
    stop("Usage: Rscript scripts/evaluate_kaggle.R <pinned archive> <group split CSV>")
  }
  stopifnot(unname(tools::md5sum(args[[1L]])) == "9c2fdc1861384f0e0da283832aa4e526")
  csv <- unz(args[[1L]], "all_tickets_processed_improved_v3.csv")
  data <- read.csv(csv, encoding = "UTF-8", colClasses = "character", na.strings = NULL)
  stopifnot(identical(names(data), c("Document", "Topic_group")), nrow(data) == 47837L)
  manifest <- read.csv(args[[2L]], colClasses = c("integer", "integer", "character"))
  stopifnot(identical(names(manifest), c("source_row", "group_id", "partition")))
  print(evaluate_partition(data$Document, data$Topic_group, manifest))
}
