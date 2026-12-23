**Runtime Comparison and Speedup Factor: Pure-Python Loop vs NumPy Vectorized World Construction**

*Group Stamp: Abdul Mohiz (534658) | Alyan Khan (534664) | Ammar Hassan (534672)*

| Grid Size (N) | Total Cells | Loop Mean (ms) | Loop 95% CI (ms) | Vectorized Mean (ms) | Vec 95% CI (ms) | Speedup (x) |
| ------------- | ----------- | -------------- | ---------------- | -------------------- | --------------- | ----------- |
| 20            | 400         | 0.852          | 0.091            | 0.504                | 0.023           | 1.69        |
| 22            | 484         | 1.192          | 0.183            | 1.052                | 0.018           | 1.13        |
| 30            | 900         | 3.341          | 0.043            | 1.396                | 0.03            | 2.39        |
