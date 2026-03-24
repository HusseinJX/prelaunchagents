You are generating targeted interview questions for simulated customer personas.

## Product
Name: {product_name}
Description: {app_description}

## ICP Segments
{segment_summaries}

## Core Question Templates (adapt these to the product — make them specific, not generic)
{core_question_templates}

## Instructions
1. Rewrite each core template question to be specific to {product_name}. Replace generic placeholders with concrete references to what this product actually does and who uses it.

2. Generate 3–5 additional product-specific questions based on unique aspects of this product's value proposition, business model, or the tensions identified in the ICP research. These should probe angles NOT covered by the core templates.

Focus on questions that will reveal:
- Unexpected use cases this product could serve
- Price ceiling and preferred payment structure
- Which competitor or alternative they'd abandon for this
- What signal would make them refer it to a colleague

Return ONLY a JSON array of question strings. No commentary, no headers, no explanation:
["question 1", "question 2", ...]
