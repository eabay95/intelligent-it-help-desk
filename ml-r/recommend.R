rank_steps <- function(title, description, steps) {
  if (!length(steps)) return(integer())

  tokenize <- function(text) {
    words <- strsplit(tolower(text), "[^a-z0-9]+")[[1]]
    stopwords <- c("the", "and", "for", "with", "that", "this", "from",
                   "can", "when", "but", "are", "was", "not", "vpn")
    words[nchar(words) > 1L & !words %in% stopwords]
  }

  documents <- lapply(steps, tokenize)
  vocabulary <- unique(unlist(documents, use.names = FALSE))
  if (!length(vocabulary)) return(integer())

  counts <- function(words) {
    tabulate(match(words, vocabulary), nbins = length(vocabulary))
  }

  terms <- do.call(rbind, lapply(documents, counts))
  idf <- log((1 + length(steps)) / (1 + colSums(terms > 0))) + 1
  vectors <- sweep(terms, 2, idf, "*")
  query <- counts(tokenize(paste(title, description))) * idf
  if (!any(query > 0)) return(integer())

  norms <- sqrt(rowSums(vectors^2)) * sqrt(sum(query^2))
  scores <- as.numeric(vectors %*% query) / pmax(norms, .Machine$double.eps)
  ranked <- order(scores, decreasing = TRUE)
  ranked[scores[ranked] > 0]
}
