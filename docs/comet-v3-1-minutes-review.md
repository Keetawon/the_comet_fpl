# Comet V3.1 minutes review

Use the [single-forward replay](comet-v3-1-single-forward-experiment.md) or an injury replay that also includes the final lineup controls. From the research checkout with `src` on `PYTHONPATH`, run

```powershell
python -m scripts.v31_minutes_review --report paired.json
```

With no results the review returns `pending`, the scheduled player-fixture count and the mean absolute difference in projected minutes. This difference describes how much forecasts moved. Accuracy metrics stay empty.

Once a separate BI export contains final results, use the same report and its exact original V3 forecast. Supply a later registered primary forecast and its retained checkpoint so the review can check the official FPL event status.

```powershell
python -m scripts.v31_minutes_review --report paired.json --forecast original.jsonl --bi later-export --latest later-primary.jsonl --database forecast-source.duckdb --output review.json
```

The optional output must be a fresh file. Otherwise the script prints JSON. It reads the replay digest, checks its paired counts and, for scoring, verifies the BI manifest, source tables and registered primary forecast. It requires the same season, roster, fixtures, kickoff times, clubs and venues. A change to the schedule invalidates the comparison. It never opens the live database.

The review uses `paired_v3` and `bench_single_lineup` at the original availability inputs. The [forward competition experiment](comet-v3-1-forward-pool-experiment.md) also includes `pool_lineup` at those same inputs. Hypothetical returns stay separate. Each player-fixture receives equal weight within its own gameweek, including explicit zero minutes. A week stays pending until the official event has both `finished` and `data_checked`, the BI gameweek is final and both sources agree on every finalized fixture. An incomplete set of finalized player details withholds the entire week's scores, including both legs of a double.

- **Minutes MAE** measures the average absolute error in minutes.
- **Brier scores** measure mean squared probability errors for playing any minutes, playing at least 60 minutes in one fixture and starting. Two 30-minute appearances count as two misses of the 60-minute threshold. A missing start flag reduces only the measured start denominator.
- **Change** equals the lineup score minus the paired V3 score. Negative values indicate smaller errors on that same sample.
- **Pool comparisons** use the shared forward decision minus the previous lineup (`pool_minus_xi`) or minus paired V3 (`pool_minus_v3`). Before finality, `mean_abs_pool_vs_xi_minutes` describes only the difference in forecast minutes.

This is a local diagnostic. The replay digest excludes the creation timestamp, so a successful check cannot prove independent pre-deadline registration. A single forecast horizon shares fixtures, players and assumptions. The review supplies no confidence interval, promotion decision or evidence of long-run improvement.
