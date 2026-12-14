# Price Tracing

When you click a cell in a preview and trace it, Haute explains that value from the same execution the preview used. It finds the clicked row in each upstream node's output and shows what happened to it at every step, so the trace always shows the data you see in the preview. It is not a separate calculation for one row.

The trace panel shows each step as a card, and opens on the clicked node's card.

- Steps that only pass the row through are hidden; you can reveal them.
- Each card shows what its step did: the columns it added or changed and the formula evaluated on your row. Banding, Rating Step, Model Scoring, Apply Optimisation, Expander and Source Switch nodes show extra detail.
- Derivation rows show how each input the value depends on was calculated.
- A chain of multiplications and additions is drawn as a waterfall.
- A model of a family Haute trains (CatBoost, XGBoost, LightGBM, t-boost, EBM or GLM) shows a ladder of contributions up to its linear predictor or raw score, then the prediction.
- Every card and derivation row links to its step and to its node on the canvas.

The first trace runs through the pipeline and caches the result. Every trace after that on the same pipeline pulls from cache - click a different row, a different column, and the answer appears instantly. The cache is keyed to your pipeline's structure, so it refreshes automatically when you change something.
