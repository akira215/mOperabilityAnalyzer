/*
 * markov.h - Cross-platform C ABI of the linked Markov operability model.
 *
 * This is the core of the application: the *linked* Markov-chain model of the
 * thesis (section 6.3, figure 6.12). Every operation of a task sequence is a
 * two-state Markov chain - 0 = not workable, 1 = workable - whose transition
 * probabilities depend on the calendar month. A finished operation influences
 * the operations that follow it:
 *
 *   * an *influence period* of D timesteps is drawn from the empirical
 *     distribution of D for that pair (section 6.3.2) and the operations that
 *     follow the finished one are forced workable until it runs out. The period
 *     is a window in project time - it starts when the operation stops and
 *     elapses with the clock - so it can be over before a distant successor
 *     starts, which leaves that successor only the cross-transition below
 *     (figure 6.6, step 6). Periods that overlap keep the latest end, since a
 *     workable timestep for one operation is workable for all of them;
 *   * outside an influence period the successor's *first* symbol is drawn
 *     from the cross-transition probability P(i_p -> j_q) of equation 6.1 -
 *     the state of the predecessor at the instant it finished - and every
 *     later symbol from the successor's own chain (section 6.3.3);
 *   * the first operation of a chain draws its first symbol from its own
 *     Markov probabilities (section 6.3.4);
 *   * a *coupled* pair (section 6.4.3, table 6.1) is one chain over the four
 *     joint states of the two workabilities - 0 = [0 0], 1 = [0 1], 2 = [1 0],
 *     3 = [1 1] - because the second operation has to start the timestep the
 *     first one ends: the pair is scheduled only when the first operation's work
 *     is followed immediately by the second one's, so a stop rolls both back to
 *     the start of the pair's wait. The operations around the pair keep the
 *     influence periods and cross-transitions above, and the pair itself has no
 *     effect on what precedes it.
 *
 * One simulated year is one sample of the downtime distribution. `markov_run`
 * fills the "dwt" array of Table 4.3 - the downtime of every operation, the
 * total downtime and the project duration, with NaN marking a year that did
 * not finish - and `markov_ecdf_table` turns those samples into the downtime
 * vs. cumulative-probability table of section 4.4, with the
 * Dvoretzky-Kiefer-Wolfowitz band of equation 4.3.
 *
 * The ABI is plain C (`extern "C"`, no __declspec, no __stdcall) so the same
 * source builds as a shared library on Windows (markov.dll), Linux
 * (libmarkov.so) and macOS (libmarkov.dylib) and loads from Python via
 * `ctypes`.
 *
 * Conventions
 * -----------
 *   * The calendar month of a sample is given 1-based (1 = January ... 12 =
 *     December); every *per-month output* is a length-12 array indexed 0-based
 *     (index 0 = January), like the rest of the application.
 *   * A timestep is `step_minutes` long (60 = one hour). Durations and waiting
 *     times are in hours; the timestep is the resolution of the whole model,
 *     and 1440 must be divisible by `step_minutes`.
 *   * A simulated year is a non-leap calendar year of 365 days, so a year is
 *     always the same number of timesteps and a start date can be any of them.
 *   * Models are immutable once prepared; `markov_run` may be called on the
 *     same model as often as needed (one call per start date, say).
 *
 * Every function returns `MARKOV_OK` (0) or a negative error code, except
 * `markov_free` and `markov_version`. `markov_ecdf_table`, `markov_influence`
 * and `markov_monthly` / `markov_cross` write into caller buffers and return
 * the number of entries they hold, so a caller can size a buffer by asking
 * first (a null buffer or too small a capacity writes nothing).
 */
#ifndef MARKOV_H
#define MARKOV_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32) && defined(MARKOV_BUILD_SHARED)
/* When building the shared library on Windows, export the symbol. */
#define MARKOV_CORE_API __declspec(dllexport)
#else
#define MARKOV_CORE_API
#endif

/*: Everything went well. */
#define MARKOV_OK 0
/*: A pointer, a count, a probability or a month index was out of range. */
#define MARKOV_ERROR_ARGUMENT (-1)
/*: Memory for the model could not be allocated. */
#define MARKOV_ERROR_ALLOCATION (-2)
/*: The operations do not form a sequence (a cycle, or a missing predecessor). */
#define MARKOV_ERROR_GRAPH (-3)
/*: The model handle handed to a function is null or already freed. */
#define MARKOV_ERROR_MODEL (-4)
/*: A coupled pair this record cannot carry: its two operations were never
 *  workable at the same timestep, so the joint chain of section 6.4.3 has no
 *  state [1 1] to work in. */
#define MARKOV_ERROR_COUPLED (-5)
/*: A coupling the model cannot express: a pair chained to a second coupling
 *  (two couplings through one operation), or a pair one of whose operations
 *  does not run in one go. */
#define MARKOV_ERROR_COUPLED_CHAIN (-6)

/*: Opaque per-sequence model: the estimated chains, cross-transitions and
 *  influence-period distributions of one task sequence. */
typedef struct markov_model markov_model;

/*: Version of the model this library implements ("thesis-6.4/<abi>"). */
MARKOV_CORE_API const char* markov_version(void);

/*
 * Estimate every chain, cross-transition and influence-period distribution of
 * a task sequence from a workable/unworkable record, and return the model.
 *
 * @param workable        n_ops x n_samples bytes, row op, column sample: 1 where
 *                        operation `op` could work at that sample, 0 elsewhere.
 * @param n_ops           Number of operations in the sequence (>= 1).
 * @param n_samples       Number of samples in the record (>= 2).
 * @param month           n_samples entries, the 1-based calendar month of each sample.
 * @param step_minutes    Length of one sample in minutes (1..1440, dividing 1440).
 * @param duration_hours  n_ops entries: the work the operation needs, in hours.
 * @param mode            n_ops entries: 0 = uninterruptible (the work has to be
 *                        done in one go), 1 = continuous (it may be stopped and
 *                        resumed, at the cost of the hours below).
 * @param suspend_hours   n_ops entries: hours needed to secure a stop.
 * @param resume_hours    n_ops entries: hours needed to resume after a stop.
 * @param predecessor     n_ops entries: index of the operation that must finish
 *                        before this one starts, -1 for an operation that starts
 *                        with the project. Every operation has at most one.
 * @param coupled         n_ops entries: 1 when this operation is *coupled* to its
 *                        predecessor - it has to start the timestep the
 *                        predecessor ends, with no waiting at all - and 0
 *                        otherwise. The thesis calls the *first* operation of such
 *                        a pair the coupled one (it is the one whose finish
 *                        nothing may follow but the other's start); this array
 *                        marks the operation that carries the relation, so
 *                        `coupled[op] != 0` also means "op's predecessor and op
 *                        are one chain". `coupled[op]` must be 0 or 1, and 1 needs
 *                        a predecessor.
 * @param out_model       [out] The new model; release it with `markov_free`.
 * @param report          [out, 8 ints, may be NULL] [0] elapsed ms, [1] n_ops,
 *                        [2] n_samples, [3] timesteps per simulated year,
 *                        [4] operation index of the deepest chain, [5] coupled
 *                        pairs in the model, [6..7] reserved.
 *
 * A sequence whose predecessors form a cycle is refused with
 * `MARKOV_ERROR_GRAPH`, since such a sequence has no starting operation. A
 * record in which a coupled pair is never workable at the same timestep is
 * refused with `MARKOV_ERROR_COUPLED` (its joint state [1 1] never occurs, so
 * the pair could never work and a zero probability would mean an endless wait),
 * and a coupling the model cannot express - two couplings through one operation,
 * or a pair member that does not run in one go - with
 * `MARKOV_ERROR_COUPLED_CHAIN`.
 */
MARKOV_CORE_API int markov_prepare(const unsigned char* workable,
                                   int n_ops,
                                   int n_samples,
                                   const int* month,
                                   int step_minutes,
                                   const double* duration_hours,
                                   const int* mode,
                                   const double* suspend_hours,
                                   const double* resume_hours,
                                   const int* predecessor,
                                   const int* coupled,
                                   markov_model** out_model,
                                   int* report);

/*
 * Simulate `n_years` years of the sequence, each starting at `start_step`, and
 * write one sample per year (the "dwt" array of Table 4.3).
 *
 * @param model            A model from `markov_prepare`.
 * @param n_years          Years to simulate (>= 1). One year = one sample.
 * @param start_step       First timestep of the year, 0 = 1 January 00:00 ...
 *                         (steps_per_year - 1), see `markov_start_step`.
 * @param seed             Seed of the random stream; 0 picks a random one.
 * @param linked           1 = the linked model of section 6.3, 0 = the same
 *                         operations without links (the independent baseline:
 *                         no influence periods, every first symbol from the
 *                         operation's own chain).
 * @param downtime_hours   [out] n_years x n_ops hours (row year, column op),
 *                         NaN for a year that did not finish.
 * @param total_downtime   [out] n_years hours: the sum of the operations.
 * @param project_hours    [out] n_years hours: start of the first operation to
 *                         the end of the last one.
 * @param monthly_waiting_mean [out, may be NULL] n_ops x 12 hours: mean waiting
 *                         time (timesteps since the operation last worked)
 *                         observed in each calendar month.
 * @param monthly_waiting_sd   [out, may be NULL] n_ops x 12 hours: its standard
 *                         deviation.
 * @param monthly_workability  [out, may be NULL] n_ops x 12 fraction of the
 *                         timesteps observed in that month that were workable.
 * @param report           [out, 8 ints, may be NULL] [0] elapsed ms, [1] years
 *                         that did not finish inside the 10-year cap, [2]
 *                         timesteps simulated, [3] operations, [4] timesteps per
 *                         year, [5..7] reserved.
 */
MARKOV_CORE_API int markov_run(const markov_model* model,
                               int n_years,
                               int start_step,
                               unsigned int seed,
                               int linked,
                               double* downtime_hours,
                               double* total_downtime,
                               double* project_hours,
                               double* monthly_waiting_mean,
                               double* monthly_waiting_sd,
                               double* monthly_workability,
                               int* report);


/*
 * Turn a calendar date into the `start_step` of `markov_run`.
 *
 * @param month        1..12 (the model is of a non-leap year: February has 28 days).
 * @param day          1..(days in that month).
 * @param hour         0..23.
 * @param step_minutes Length of one timestep, as given to `markov_prepare`.
 * @param out_step     [out] The timestep, 0 = 1 January 00:00.
 */
MARKOV_CORE_API int markov_start_step(int month,
                                      int day,
                                      int hour,
                                      int step_minutes,
                                      int* out_step);

/*
 * Turn one sample per year into the downtime table of section 4.4: the
 * empirical distribution of the downtime, with the
 * Dvoretzky-Kiefer-Wolfowitz confidence band of equation 4.3.
 *
 * The rows are the grid 0, step_hours, 2 * step_hours, ... and end on the first
 * value above the largest sample, where the cumulative probability is 1.
 * Samples that are NaN (a year that did not finish) are left out of n.
 *
 * @param samples       n samples of downtime, in hours.
 * @param n             Number of samples (>= 1).
 * @param step_hours    Height of a row, in hours (> 0).
 * @param alpha         Confidence level of the band (0 < alpha < 1; 0.05 = 95%).
 * @param tight         0 = the bound of equation 4.3, sqrt(ln(2/alpha) / n);
 *                      1 = the tight Massart-DKW bound, sqrt(ln(2/alpha) / 2n).
 * @param max_rows      Capacity of the four output buffers.
 * @param downtime      [out] Row heights, in hours.
 * @param probability   [out] F(x) = fraction of the samples <= the row.
 * @param lower         [out] Lower confidence bound of F.
 * @param upper         [out] Upper confidence bound of F.
 *
 * @return The number of rows, or a negative error code. When that number
 *         exceeds `max_rows`, nothing is written (ask again with a bigger
 *         buffer). `MARKOV_ERROR_ARGUMENT` (without writing) when no sample is
 *         finite: a band around nothing would be a lie.
 */
MARKOV_CORE_API int markov_ecdf_table(const double* samples,
                                      int n,
                                      double step_hours,
                                      double alpha,
                                      int tight,
                                      int max_rows,
                                      double* downtime,
                                      double* probability,
                                      double* lower,
                                      double* upper);

/*
 * The monthly chain of one operation, as estimated from the record: the
 * probabilities `markov_prepare` put in the model. Length-12 arrays, index 0 =
 * January.
 */
MARKOV_CORE_API int markov_monthly(const markov_model* model,
                                   int op,
                                   double* pi1,
                                   double* p01,
                                   double* p11);

/*
 * The cross-transition probabilities P(i_p -> j_q) of equation 6.1 for one
 * ordered pair, as estimated per calendar month:
 * `probabilities[month * 4 + i * 2 + j]`, 12 * 4 entries.
 *
 * A pair with no data (the predecessor never finished before the successor in
 * the record) falls back to the successor's own workability, see section 6.3.3.
 * `from_op` has to be the predecessor of `to_op`: a pair the sequence does not
 * link has no cross-transition to report.
 */
MARKOV_CORE_API int markov_cross(const markov_model* model,
                                 int from_op,
                                 int to_op,
                                 double* probabilities);

/*
 * The joint four-state chain of one coupled pair (section 6.4.3, table 6.1),
 * as estimated from the record. The state of the pair is
 * `2 * (first workable) + (second workable)` - 0 = [0 0], 1 = [0 1], 2 = [1 0],
 * 3 = [1 1] - and the transitions are counted per calendar month like the single
 * chains.
 *
 * @param probabilities [out] 12 * 4 * 4 entries:
 *                      `probabilities[(month * 4 + from) * 4 + to]`. A state the
 *                      record never visits has probability 0 for every transition
 *                      that involves it.
 * @param initial       [out, may be NULL] 12 * 4 entries: the joint state the pair
 *                      is in at a sample, `initial[month * 4 + state]` - the
 *                      distribution the simulation draws the pair's first joint
 *                      state from.
 *
 * `to_op` has to be the coupled successor of `from_op`: a pair the sequence does
 * not couple has no joint chain to report, and the call returns
 * `MARKOV_ERROR_ARGUMENT`.
 */
MARKOV_CORE_API int markov_coupled(const markov_model* model,
                                   int from_op,
                                   int to_op,
                                   double* probabilities,
                                   double* initial);

/*
 * The influence periods D of one ordered pair, in timesteps, sorted ascending:
 * exactly the empirical distribution the simulation draws from. Returns the
 * number of values (0 for a pair where the record holds no influence period),
 * or a negative error code; a buffer smaller than that count is left untouched.
 */
MARKOV_CORE_API int markov_influence(const markov_model* model,
                                     int from_op,
                                     int to_op,
                                     int* values,
                                     int capacity);

/*: Release a model from `markov_prepare` (NULL is ignored). */
MARKOV_CORE_API void markov_free(markov_model* model);

#ifdef __cplusplus
}
#endif

#endif /* MARKOV_H */
