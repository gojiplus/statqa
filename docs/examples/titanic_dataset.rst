Titanic example
===============

The 400 rows in ``examples/titanic/data.csv`` record survival, class, sex,
age and fare. The bundled ``run_analysis.py`` produces descriptive and
pairwise summaries. To compare first and third class at the same age
and recorded sex, run this separate example from the project root.

.. code-block:: python

   import pandas as pd
   from statqa.analysis.causal import CausalAnalyzer
   from statqa.metadata.schema import Variable, VariableType

   data = pd.read_csv("examples/titanic/data.csv")
   data = data[data.pclass.isin([1, 3])].copy()
   data["first"] = (data.pclass == 1).astype(int)
   data["female"] = data.sex.map({"female": 1, "male": 0})

   def numeric(name):
       return Variable(name=name, label=name, var_type=VariableType.NUMERIC_CONTINUOUS)

   result = CausalAnalyzer().analyze_treatment_effect(
       data, numeric("first"), numeric("survived"), [numeric("age"), numeric("female")]
   )
   estimate = result["treatment_effect"]
   print(result["n"], estimate["coefficient"], estimate["ci_lower"], estimate["ci_upper"])

The outcome is coded 0 or 1, so multiply the slope and confidence limits
by 100 for a difference in percentage points. This comparison assumes
additive associations and does not establish causation.
