Repair the initial response for the exact task instance_id `{{INSTANCE_ID}}`. Return exactly one JSON object matching the formal JSON Schema below, with no Markdown fences or surrounding text. Additional properties are forbidden.

Keep the task classification already expressed in the initial response unchanged. Only perform field mapping, required-field completion, and JSON structure repair. Do not introduce a new classification conclusion. Evidence must come only from the original task fields below. If a judgment cannot be completed reliably, use conservative values (including `unclear` where applicable), set `review_required` to true, and explain the uncertainty in `review_reasons`.

Formal JSON Schema:
{{RESULT_SCHEMA}}

Validation errors:
{{VALIDATION_ERRORS}}

Invalid initial response:
{{INVALID_RESPONSE}}

Original task fields (the same task context as the initial request; no external information):
{{ORIGINAL_TASK_FIELDS}}
