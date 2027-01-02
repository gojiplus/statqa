Titanic Dataset Analysis
========================

Survival analysis of Titanic passenger data with categorical and survival outcomes.

Dataset Overview
----------------

Historic Titanic passenger manifest with survival outcomes:

- **Demographics**: Age, sex, passenger class
- **Ticket Information**: Fare, cabin, embarkation port
- **Family**: Number of siblings/spouses, parents/children
- **Outcome**: Survival (binary)

Analysis Focus
--------------

- **Survival Rates**: By passenger class, sex, age groups
- **Effect Sizes**: Quantifying factors affecting survival
- **Missing Data**: Age and cabin information patterns
- **Stratified comparisons**: Comparing passengers within sex and age groups

Code Example
------------

.. code-block:: python

   import pandas as pd

   # Use 0 for a death and 1 for a survivor.
   groups = data.assign(age_group=pd.cut(data["age"], [0, 18, 40, 65, 100], include_lowest=True))
   rates = groups.groupby(["sex", "age_group", "pclass"], observed=True)["survived"].agg(["count", "mean"])
   print(rates)

Reading the table
-----------------

Each row gives the number of passengers with a recorded outcome and the
fraction who survived. Compare classes within the same sex and age group.
Passengers with missing ages fall outside these groups. Small groups can
yield unstable rates, and these comparisons alone cannot establish that
passenger class caused the differences.
