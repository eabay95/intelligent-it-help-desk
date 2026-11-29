# Model activation decision

**Keep `tfidf-nb-v1` active. Retain the Console SVM for offline evaluation.**

- Console-AI's pinned release declares MIT and supports offline experimentation. The publisher did not document its generation or annotation process, and regex screening cannot establish that every residual identifier is synthetic.
- The SVM led training-only grouped validation and scored 77.78% accuracy and 0.6190 macro F1 on 99 synthetic holdout rows. It improved comparable diagnostics, especially Network. The misses on Wi-Fi, MFA, and physical drive failure, small class supports, and weaker recall for Infrastructure and Communication limit confidence in real-ticket routing.
- The release offers no Other class and has too little coverage for Licensing and Performance. Security, Communication, Infrastructure, RemoteWork, and Training lack direct equivalents in the deployed category set. Sending these to Other by default would hide meaning and could misroute sensitive work.
- The serving stack's safeguards passed against the unchanged baseline. Testing the research RDS round trip established offline artifact compatibility. Its envelope is deliberately rejected by the production loader.

The comparison uses an explicit diagnostic projection only. A later release would need approved owner queues and routing rules for new categories, including a deliberate Security escalation path, and an independent operational holdout. Grow the evaluation with previously labeled operational material from an authorized source. Keep the existing training unchanged while collecting evidence.

The repository migration stores category as `VARCHAR(40)` and does not declare a category enumeration constraint. FastAPI and React enforce the current list. A future compatible rollout can keep existing ticket category values and extend the API and filter options after verifying the deployed constraints. No change is indicated now. The existing `/predict` schema, Unclassified fallback, Supabase configuration, and ticket records stayed in place.

The local research artifact is `ml-r/models/console-ai-svm-exp-v1.rds`. Keep it outside the serving path. `ml-r/models/ticket-classifier.rds` remains the default Naive Bayes model, `tfidf-nb-v1.rds` remains the rollback copy, and `tfidf-logreg-v2.rds` remains the prior challenger. [Detailed comparisons and reproduction](synthetic-model-comparison.md)
