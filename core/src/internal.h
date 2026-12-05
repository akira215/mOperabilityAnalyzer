// internal.h - Types shared by the translation units of the linked Markov core.
//
// Not installed and not part of the ABI: `markov.h` is the public contract,
// this header is the model behind it.
//
// The model of section 6.3 is estimated once (`estimate_model`, model.cpp) and
// then simulated as often as the caller likes (`simulate_years`, simulate.cpp).
// Everything the simulation needs is in `Model`, so a run touches no global
// state and two models can be simulated in any order.
#ifndef MARKOV_INTERNAL_H
#define MARKOV_INTERNAL_H

#include <cstdint>
#include <vector>

namespace markov {

//: One entry per calendar month; index 0 = January, as in the public ABI.
constexpr int kMonths = 12;

//: Execution modes, the values the public `mode` argument carries.
enum ExecutionMode {
    kUninterruptible = 0,
    kContinuous = 1,
};

//: One operation of the sequence, with the chain estimated for it.
struct Operation {
    //: Work the operation needs, in timesteps (at least 1).
    int duration_steps = 1;
    //: `kUninterruptible` or `kContinuous`.
    int mode = kUninterruptible;
    //: Timesteps needed to secure a stop / to resume (continuous mode only).
    int suspend_steps = 0;
    int resume_steps = 0;
    //: Operation that must finish first; -1 for an operation that starts the project.
    int predecessor = -1;
    //: True when this operation is coupled to its predecessor: it has to start the
    //: timestep the predecessor ends, so the two are one joint chain (section
    //: 6.4.3). Only the second operation of a pair carries the flag.
    bool coupled = false;
    //: The operation's own monthly chain (section 6.2), index 0 = January.
    double pi1[kMonths] = {};
    double p01[kMonths] = {};
    double p11[kMonths] = {};
};

//: P(i_p -> j_q | month) of equation 6.1: the successor's first symbol
//: continues the state the predecessor had when it finished.
struct CrossTransition {
    double p[kMonths][2][2] = {};
};

//: The four-state chain of a coupled pair (section 6.4.3, table 6.1).
//: The state of the pair is `2 * (first workable) + (second workable)`.
struct CoupledPair {
    //: Index of the operation that runs first; -1 when nothing is coupled here.
    int first = -1;
    //: Index of the operation that starts the timestep `first` ends.
    int second = -1;
    //: P(joint state -> joint state | month), index 0 = January.
    double p[kMonths][4][4] = {};
    //: P(joint state at a sample | month): the pair's first joint state.
    double pi[kMonths][4] = {};
};

//: Everything the simulation reads, estimated from one workable/unworkable record.
struct Model {
    int n_ops = 0;
    int n_samples = 0;
    int step_minutes = 60;
    //: 1440 / step_minutes, and 365 * that: the length of a simulated year.
    int steps_per_year = 0;
    double step_hours = 1.0;
    std::vector<Operation> operations;
    //: The operations with every predecessor before its successors.
    std::vector<int> order;
    //: Direct successors of every operation, in operation order.
    std::vector<std::vector<int>> successors;
    //: n_ops x n_ops, indexed `from * n_ops + to`; only ancestor pairs are filled.
    std::vector<CrossTransition> cross;
    //: Influence periods D of every ancestor pair, sorted ascending, indexed like
    //: `cross`. An empty vector means the record holds no period for the pair.
    std::vector<std::vector<int>> influence;
    //: One entry per coupled pair, at the index of its *first* operation; the
    //: entries whose `first` is -1 carry nothing.
    std::vector<CoupledPair> coupled;
    //: Calendar month (1..12) of every timestep of a simulated year.
    std::vector<unsigned char> year_month;
};

//: The arrays one run writes into (any of the monthly ones may be null).
struct RunTotals {
    double* downtime = nullptr;            // n_years * n_ops hours
    double* total = nullptr;               // n_years hours
    double* project = nullptr;             // n_years hours
    double* monthly_wait_sum = nullptr;    // n_ops * kMonths
    double* monthly_wait_square = nullptr; // n_ops * kMonths
    double* monthly_steps = nullptr;       // n_ops * kMonths
    double* monthly_work = nullptr;        // n_ops * kMonths
};

//: What a run cost, beyond the samples themselves.
struct RunStats {
    long long steps = 0;
    int censored = 0;
};

// -- model.cpp ---------------------------------------------------------------

//: Estimate every chain, cross-transition and influence-period distribution of
//: a record into `model`. Returns `MARKOV_OK` or a `MARKOV_ERROR_*` code.
int estimate_model(const unsigned char* workable,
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
                   Model& model);

// -- simulate.cpp ------------------------------------------------------------

//: Simulate `n_years` years from `start_step`, one sample per year.
void simulate_years(const Model& model,
                    int n_years,
                    int start_step,
                    std::uint32_t seed,
                    int linked,
                    const RunTotals& totals,
                    RunStats& stats);

}  // namespace markov

#endif  // MARKOV_INTERNAL_H
