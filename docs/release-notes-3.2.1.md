# 3.2.1 — Play image fallback

Play now tries both Nitro naming styles for each service before using a fallback.
If Docker Hub reports a missing image or denies repository access, Play tries
`org_contest_notebook` then `org-contest-notebook`, and `org_contest_judge-proxy`
then `org-contest-judge-proxy`. Network and explicit authentication errors still
stop the pull.

The new [shared runtime](https://github.com/MihneaTeodorStoica/contestant-jupyter-server)
builds the notebook and judge proxy from the same package lock. Both include
PyTorch, scikit-learn, CatBoost, XGBoost, LightGBM, pandas, NumPy, SciPy,
Polars and Transformers. The first download is larger. GPU support still
requires a compatible host.

Update with `naij play manager update --yes`. To refresh an existing workspace,
run `naij play recreate ORG/COMPETITION --pull always`. This keeps workspace data.
