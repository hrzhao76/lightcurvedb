# PostgreSQL planner test

This reproducer shows why lightcurve queries are about 10x slower on a 20x **smaller** PostgreSQL database. It fills and queries the database with the original `lightcurvedb` functions.

## Background

The simulated data has 13 modules with 2 frequencies each (26 module-frequency pairs), and one measurement per day for a year. The number of rows in `flux_measurements` is `365 * 26 * n_obj`:

| `n_obj` | Rows |
|---|---|
| 100 | 949,000 |
| 2048 | 19,435,520 |

Two functions are tested:

```python
get_instrument_lightcurve(source_id: UUID, module: str, frequency: int, limit: int = 1000000)
get_frequency_lightcurve(source_id: UUID, frequency: int, limit: int = 1000000)
```

Both run a query of this form:

```sql
WHERE source_id = ...
  AND module = ...        -- only in get_instrument_lightcurve
  AND frequency = ...
ORDER BY time
LIMIT ...
```

The script only times the calls. The SQL comes from the repo:

```
measure()                                 <- this script: only times the call
  └─ lc.get_instrument_lightcurve(...)    <- repo: lightcurves.py
       └─ cur.execute(query, {...})       <- repo: the real SQL, sent by psycopg
```

## Results

Median time per call, before and after the 11th call:

| | Function | Calls 1-10 | Calls 11-16 |
|---|---|---|---|
| **`n_obj` = 100** | instrument | 4.3 ms | **59.9 ms** |
| | frequency | 8.8 ms | **62.8 ms** |
| **`n_obj` = 100, generic plans off** | instrument | 4.4 ms | 4.1 ms |
| | frequency | 9.7 ms | 7.8 ms |
| **`n_obj` = 2048** | instrument | 5.5 ms | 5.3 ms |
| | frequency | 10.4 ms | 9.6 ms |

## Root cause

For `n_obj` = 100, PostgreSQL switches to a **generic plan** at the 11th call. A generic plan is made without knowing the value of `LIMIT`, so PostgreSQL assumes that only 10% of the matching rows are needed. This makes a full scan look cheaper than it is.

## Planner behavior

### Why the 11th call?

There are two counters of 5, one after the other:

| Calls | What happens |
|---|---|
| 1-5 | psycopg sends a normal query (`prepare_threshold = 5`) |
| 6-10 | psycopg prepares the query; PostgreSQL makes a custom plan each time |
| 11+ | PostgreSQL uses the generic plan if its estimated cost is lower |

Both counters are per connection, so the script sets the `AsyncConnectionPool` size to 1 to make every call use the same connection.

### What does the generic plan do?

For `n_obj` = 100, it walks through all 949,000 rows using `idx_flux_time`, and checks `source_id`, `module` and `frequency` row by row:

```
Limit  (cost=0.42..3971.39 rows=12 width=148) (actual time=0.111..56.413 rows=365.00 loops=1)
  ->  Index Scan Backward using idx_flux_time on flux_measurements  (cost=0.42..40371.93 rows=122 width=148) (actual time=0.111..56.389 rows=365.00 loops=1)
        Filter: ((source_id = $1) AND (module = $2) AND (frequency = $3))
        Rows Removed by Filter: 948635
```

It discards 948,635 rows to return 365. Plans are read from the innermost step outwards:

```
3. Aggregate                    pack the rows into arrays
    2. Limit                    stop once there are LIMIT rows
        1. Index Scan Backward  find the matching rows
```

### Why does it look cheap?

**1. PostgreSQL estimates 122 matching rows.** It divides the total by the number of distinct values in each column:

$$\frac{949{,}000}{100 \times 13 \times 6} = 121.67 \approx 122$$

The actual number is 365. PostgreSQL treats `module` and `frequency` as independent (13 x 6 = 78 pairs), but only 26 pairs exist.

**2. It assumes that only 12 of them are needed.** `LIMIT` is an unknown `$4`, so `count_est` is negative and a hard-coded 10% is used: 122 x 0.10 ≈ 12. From [`adjust_limit_rows_costs`](https://github.com/postgres/postgres/blob/0c9486b3236da3b55a8e1fd546d0ce32de55a41d/src/backend/optimizer/util/pathnode.c#L3931):

```c
if (count_est > 0)
    count_rows = (double) count_est;
else
    count_rows = clamp_row_est(input_rows * 0.10);
```

**3. It scales down the cost of the scan to match:**

$$0.42 + (40371.93 - 0.42) \times \frac{12}{122} = 3971.39$$

**4. The generic plan now looks cheaper than the custom plan:**

| Plan | Estimated total cost | Actual time |
|---|---|---|
| Generic | **3,971.81** | 56.6 ms |
| Custom | 13,803.99 | **3.1 ms** |

In reality, `LIMIT` is 1,000,000 and only 365 rows match, so the scan never stops early.

### Why is `n_obj` = 2048 not affected?

The cost of the full scan grows with the table, but each source still has 9,490 rows. Even after the 10% assumption, the full scan would cost about 81,000 (scaled from `n_obj` = 100), compared with 32,588 for the custom plan. PostgreSQL therefore avoids the full scan.

## Proposed fix

TODO: TEST a new index size and write time
idx_flux_source_id -> idx_flux_source_freq_time？ 

```sql
CREATE INDEX idx_flux_source_freq_time
    ON flux_measurements (source_id, frequency, time);
```

With this index, the generic plan reads 2,920 rows instead of 949,000:

| Median of calls 11-16 | Function | Current | With the index |
|---|---|---|---|
| **`n_obj` = 100** | instrument | 59.9 ms | **1.9 ms** |
| | frequency | 62.8 ms | **5.3 ms** |
| **`n_obj` = 2048** | instrument | 5.3 ms | **1.5 ms** |
| | frequency | 9.6 ms | **5.6 ms** |


```
postgres=# CREATE DATABASE lc_index_test TEMPLATE lc_repro_n2048;
CREATE DATABASE
postgres=# \c lc_index_test
You are now connected to database "lc_index_test" as user "postgres".
lc_index_test=# \timing on
Timing is on.
lc_index_test=# CREATE INDEX idx_flux_source_freq_time
lc_index_test-#     ON flux_measurements (source_id, frequency, time);
CREATE INDEX
Time: 7211.586 ms (00:07.212)

lc_index_test=# SELECT pg_size_pretty(pg_relation_size('idx_flux_source_freq_time'));
 pg_size_pretty 
----------------
 327 MB
(1 row)

Time: 7.374 ms
```

## Set up the PostgreSQL DB
```sh
uv venv

source .venv/bin/activate
uv pip install -e . # install lightcurvedb

cd tests/test_planner

docker run -d --name lc_repro -e POSTGRES_PASSWORD=password \
  -p 127.0.0.1:5544:5432 -v lc_repro_data:/var/lib/postgresql postgres:18-alpine

python repro_slow_lightcurve.py load --n-object 100

[lc_repro_n100] loading 949,000 measurements ...
  day 0/365
  day 30/365
  day 60/365
  day 90/365
  day 120/365
  day 150/365
  day 180/365
  day 210/365
  day 240/365
  day 270/365
  day 300/365
  day 330/365
  day 360/365
[lc_repro_n100] frozen, 27 s
[lc_repro_n100_indexed] frozen

# to check the docker volume size 
docker system df -v | sed -n '/lc_repro_data/,/^ *$/p'

lc_repro_data                                                      1         791.6MB

python repro_slow_lightcurve.py load --n-object 2048

[lc_repro_n2048] loading 19,435,520 measurements ...
  day 0/365
  day 30/365
  day 60/365
  day 90/365
  day 120/365
  day 150/365
  day 180/365
  day 210/365
  day 240/365
  day 270/365
  day 300/365
  day 330/365
  day 360/365
[lc_repro_n2048] frozen, 688 s
[lc_repro_n2048_indexed] frozen

docker system df -v | sed -n '/lc_repro_data/,/^ *$/p'
lc_repro_data                                                      1         8.815GB
```
to clean up the space,
```sh
docker rm -f lc_repro
docker volume rm lc_repro_data
```


## log for n_obj=100

Run: `python repro_slow_lightcurve.py test --n-object 100`. 
The log is:   
``` text

########## n_object = 100 (source SIM-00000) ##########

=== 1. Repo as it is now
get_instrument_lightcurve
  ms per call: 15 6 4 5 4 5 4 4 4 4 111 81 57 57 56 62
  median of calls 1-10: 4.3 ms | calls 11-16: 59.9 ms | 13.9x
get_frequency_lightcurve
  ms per call: 10 9 10 9 8 8 9 8 9 8 63 62 60 64 66 63
  median of calls 1-10: 8.8 ms | calls 11-16: 62.8 ms | 7.1x
  prepared: 5 custom plans, 6 generic plans
  prepared: 5 custom plans, 6 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=3971.80..3971.81 rows=1 width=338) (actual time=56.603..56.604 rows=1.00 loops=1)
      Buffers: shared hit=20077
      ->  Limit  (cost=0.42..3971.39 rows=12 width=148) (actual time=0.111..56.413 rows=365.00 loops=1)
            Buffers: shared hit=20077
            ->  Index Scan Backward using idx_flux_time on flux_measurements  (cost=0.42..40371.93 rows=122 width=148) (actual time=0.111..56.389 rows=365.00 loops=1)
                  Filter: ((source_id = $1) AND (module = $2) AND (frequency = $3))
                  Rows Removed by Filter: 948635
                  Index Searches: 1
                  Buffers: shared hit=20077
    Planning:
      Buffers: shared hit=4 read=1
    Planning Time: 0.043 ms
    Execution Time: 56.639 ms

=== 2. Same code, reusable plans turned off
get_instrument_lightcurve
  ms per call: 15 4 5 5 4 4 4 4 4 4 4 4 4 4 4 4
  median of calls 1-10: 4.4 ms | calls 11-16: 4.1 ms | 0.9x
get_frequency_lightcurve
  ms per call: 11 9 9 14 8 8 11 11 8 11 8 11 8 8 11 8
  median of calls 1-10: 9.7 ms | calls 11-16: 7.8 ms | 0.8x
  prepared: 11 custom plans, 0 generic plans
  prepared: 11 custom plans, 0 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=13803.98..13803.99 rows=1 width=338) (actual time=3.077..3.078 rows=1.00 loops=1)
      Buffers: shared hit=7108
      ->  Limit  (cost=13796.36..13796.90 rows=217 width=148) (actual time=2.980..3.001 rows=365.00 loops=1)
            Buffers: shared hit=7108
            ->  Sort  (cost=13796.36..13796.90 rows=217 width=148) (actual time=2.980..2.988 rows=365.00 loops=1)
                  Sort Key: flux_measurements."time"
                  Sort Method: quicksort  Memory: 73kB
                  Buffers: shared hit=7108
                  ->  Bitmap Heap Scan on flux_measurements  (cost=102.47..13787.94 rows=217 width=148) (actual time=1.053..2.934 rows=365.00 loops=1)
                        Recheck Cond: (source_id = '06b16fc1-64c5-7cbb-8000-e42f945c9527'::uuid)
                        Filter: ((module = 'i1'::text) AND (frequency = '90'::smallint))
                        Rows Removed by Filter: 9125
                        Heap Blocks: exact=7098
                        Buffers: shared hit=7108
                        ->  Bitmap Index Scan on idx_flux_source_id  (cost=0.00..102.41 rows=9332 width=0) (actual time=0.514..0.514 rows=9490.00 loops=1)
                              Index Cond: (source_id = '06b16fc1-64c5-7cbb-8000-e42f945c9527'::uuid)
                              Index Searches: 1
                              Buffers: shared hit=10
    Planning:
      Buffers: shared hit=5
    Planning Time: 0.091 ms
    Execution Time: 3.115 ms

=== 3. Repo as it is now + new index
get_instrument_lightcurve
  ms per call: 12 3 3 3 2 3 2 2 2 3 2 2 2 2 2 2
  median of calls 1-10: 2.5 ms | calls 11-16: 1.9 ms | 0.7x
get_frequency_lightcurve
  ms per call: 11 10 7 6 6 6 9 6 8 6 6 6 5 5 5 5
  median of calls 1-10: 6.5 ms | calls 11-16: 5.3 ms | 0.8x
  prepared: 5 custom plans, 6 generic plans
  prepared: 5 custom plans, 6 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=596.40..596.41 rows=1 width=338) (actual time=0.722..0.722 rows=1.00 loops=1)
      Buffers: shared hit=2687
      ->  Limit  (cost=0.42..595.98 rows=12 width=148) (actual time=0.009..0.645 rows=365.00 loops=1)
            Buffers: shared hit=2687
            ->  Index Scan using idx_flux_source_freq_time on flux_measurements  (cost=0.42..6055.28 rows=122 width=148) (actual time=0.008..0.632 rows=365.00 loops=1)
                  Index Cond: ((source_id = $1) AND (frequency = $3))
                  Filter: (module = $2)
                  Rows Removed by Filter: 2555
                  Index Searches: 1
                  Buffers: shared hit=2687
    Planning:
      Buffers: shared hit=4 read=1
    Planning Time: 0.037 ms
    Execution Time: 0.747 ms

```

## log for n_obj=2048

Run: `python repro_slow_lightcurve.py test --n-object 2048`. 
The log is:   

``` text

########## n_object = 2048 (source SIM-00000) ##########

=== 1. Repo as it is now
get_instrument_lightcurve
  ms per call: 14 6 6 6 5 7 5 5 5 5 5 5 5 5 5 5
  median of calls 1-10: 5.3 ms | calls 11-16: 5.0 ms | 0.9x
get_frequency_lightcurve
  ms per call: 9 9 9 11 9 9 9 9 9 10 9 9 9 12 9 12
  median of calls 1-10: 9.0 ms | calls 11-16: 9.2 ms | 1.0x
  prepared: 11 custom plans, 0 generic plans
  prepared: 5 custom plans, 6 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=32620.77..32620.78 rows=1 width=338) (actual time=5.158..5.158 rows=1.00 loops=1)
      Buffers: shared hit=9360
      ->  Limit  (cost=32612.81..32613.37 rows=227 width=148) (actual time=5.064..5.083 rows=365.00 loops=1)
            Buffers: shared hit=9360
            ->  Sort  (cost=32612.81..32613.37 rows=227 width=148) (actual time=5.064..5.071 rows=365.00 loops=1)
                  Sort Key: flux_measurements."time"
                  Sort Method: quicksort  Memory: 73kB
                  Buffers: shared hit=9360
                  ->  Bitmap Heap Scan on flux_measurements  (cost=107.47..32603.92 rows=227 width=148) (actual time=1.315..5.013 rows=365.00 loops=1)
                        Recheck Cond: (source_id = '06b16fcb-6490-7331-8000-f4895ace8df8'::uuid)
                        Filter: ((module = 'i1'::text) AND (frequency = '90'::smallint))
                        Rows Removed by Filter: 9125
                        Heap Blocks: exact=9350
                        Buffers: shared hit=9360
                        ->  Bitmap Index Scan on idx_flux_source_id  (cost=0.00..107.41 rows=9463 width=0) (actual time=0.541..0.541 rows=9490.00 loops=1)
                              Index Cond: (source_id = '06b16fcb-6490-7331-8000-f4895ace8df8'::uuid)
                              Index Searches: 1
                              Buffers: shared hit=10
    Planning:
      Buffers: shared hit=4 read=1
    Planning Time: 0.135 ms
    Execution Time: 5.217 ms

=== 2. Same code, reusable plans turned off
get_instrument_lightcurve
  ms per call: 13 5 5 5 5 5 5 5 5 5 6 5 5 5 5 5
  median of calls 1-10: 5.0 ms | calls 11-16: 5.0 ms | 1.0x
get_frequency_lightcurve
  ms per call: 10 9 10 10 10 10 10 10 10 9 9 9 9 9 9 10
  median of calls 1-10: 9.8 ms | calls 11-16: 9.3 ms | 0.9x
  prepared: 11 custom plans, 0 generic plans
  prepared: 11 custom plans, 0 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=32620.77..32620.78 rows=1 width=338) (actual time=4.457..4.457 rows=1.00 loops=1)
      Buffers: shared hit=9360
      ->  Limit  (cost=32612.81..32613.37 rows=227 width=148) (actual time=4.330..4.352 rows=365.00 loops=1)
            Buffers: shared hit=9360
            ->  Sort  (cost=32612.81..32613.37 rows=227 width=148) (actual time=4.329..4.339 rows=365.00 loops=1)
                  Sort Key: flux_measurements."time"
                  Sort Method: quicksort  Memory: 73kB
                  Buffers: shared hit=9360
                  ->  Bitmap Heap Scan on flux_measurements  (cost=107.47..32603.92 rows=227 width=148) (actual time=1.363..4.274 rows=365.00 loops=1)
                        Recheck Cond: (source_id = '06b16fcb-6490-7331-8000-f4895ace8df8'::uuid)
                        Filter: ((module = 'i1'::text) AND (frequency = '90'::smallint))
                        Rows Removed by Filter: 9125
                        Heap Blocks: exact=9350
                        Buffers: shared hit=9360
                        ->  Bitmap Index Scan on idx_flux_source_id  (cost=0.00..107.41 rows=9463 width=0) (actual time=0.564..0.564 rows=9490.00 loops=1)
                              Index Cond: (source_id = '06b16fcb-6490-7331-8000-f4895ace8df8'::uuid)
                              Index Searches: 1
                              Buffers: shared hit=10
    Planning:
      Buffers: shared hit=5
    Planning Time: 0.100 ms
    Execution Time: 4.521 ms

=== 3. Repo as it is now + new index
get_instrument_lightcurve
  ms per call: 9 2 2 2 3 3 2 2 2 2 2 2 2 2 2 2
  median of calls 1-10: 2.4 ms | calls 11-16: 1.7 ms | 0.7x
get_frequency_lightcurve
  ms per call: 7 7 6 6 6 7 7 6 6 7 5 5 5 5 5 5
  median of calls 1-10: 6.5 ms | calls 11-16: 5.3 ms | 0.8x
  prepared: 5 custom plans, 6 generic plans
  prepared: 5 custom plans, 6 generic plans

  Plan of get_instrument_lightcurve on its next call:
    Aggregate  (cost=626.90..626.91 rows=1 width=338) (actual time=0.830..0.830 rows=1.00 loops=1)
      Buffers: shared hit=2918
      ->  Limit  (cost=0.56..626.49 rows=12 width=148) (actual time=0.010..0.753 rows=365.00 loops=1)
            Buffers: shared hit=2918
            ->  Index Scan using idx_flux_source_freq_time on flux_measurements  (cost=0.56..6364.15 rows=122 width=148) (actual time=0.009..0.740 rows=365.00 loops=1)
                  Index Cond: ((source_id = $1) AND (frequency = $3))
                  Filter: (module = $2)
                  Rows Removed by Filter: 2555
                  Index Searches: 1
                  Buffers: shared hit=2918
    Planning:
      Buffers: shared hit=4 read=1
    Planning Time: 0.051 ms
    Execution Time: 0.858 ms
```


## bench write

``` text

copying lc_repro_n100 ...
copying lc_repro_n100_indexed ...
2,600 rows per day, mode=json
 day   current index    + new index
   1           62 ms          57 ms
   2           52 ms          56 ms
   3           53 ms          60 ms
   4           49 ms          56 ms
   5           53 ms          54 ms
   6           52 ms          64 ms
   7           51 ms          62 ms
   8           47 ms          56 ms
   9           49 ms          55 ms
  10           64 ms          60 ms
  11           50 ms          56 ms
  12           47 ms          52 ms
  13           50 ms          51 ms
  14           49 ms          51 ms
  15           51 ms          50 ms
  16           46 ms          53 ms
  17           50 ms          51 ms
  18           46 ms          58 ms
  19           58 ms          56 ms
  20           51 ms          57 ms

median         50 ms          56 ms   -> +11%


copying lc_repro_n2048 ...
copying lc_repro_n2048_indexed ...
53,248 rows per day, mode=json
 day   current index    + new index
   1         3289 ms        5641 ms
   2         2594 ms        3584 ms
   3         1702 ms        3655 ms
   4         2582 ms        3516 ms
   5         1596 ms        3615 ms
   6         2563 ms        3534 ms
   7         2192 ms        4256 ms
   8         2579 ms        3745 ms
   9         2115 ms        3836 ms
  10         2611 ms        3180 ms
  11         1653 ms        3599 ms
  12         2744 ms        3366 ms
  13         1633 ms        3803 ms
  14         2254 ms        3147 ms
  15         1747 ms        3606 ms
  16         3074 ms        3282 ms
  17         1756 ms        3639 ms
  18         2699 ms        3541 ms
  19         1621 ms        4039 ms
  20         3495 ms        2746 ms

```