// model.cpp - Estimation of the linked Markov model (thesis section 6.3).
//
// Everything here is frequency counting over one workable/unworkable record:
//
//   * the monthly chain of every operation, Pi1 / P01 / P11 (section 6.2);
//   * the cross-transition probabilities P(i_p -> j_q) of equation 6.1, which
//     describe how a successor's first symbol follows the state its
//     predecessor had when it finished (section 6.3.3);
//   * the empirical distribution of the influence period D of every ordered
//     pair (section 6.3.2): the timesteps between a 1 -> 0 transition of the
//     first operation and the first 0 of the second one, discarded when the
//     first operation makes another 1 -> 0 transition inside the period.
//
// Nothing in this file knows about random numbers: the same record always
// yields the same model.
#include "internal.h"

#include "markov.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <utility>

namespace markov {
namespace {

//: Length of the months of a simulated year (the model is of a non-leap year).
constexpr int kDaysPerMonth[kMonths] = {31, 28, 31, 30, 31, 30,
                                        31, 31, 30, 31, 30, 31};

//: Hours -> timesteps, rounding up: half an hour of work still needs a step.
int steps_for_hours(double hours, int step_minutes) {
    if (!(hours > 0.0)) {
        return 0;
    }
    const double steps = std::ceil(hours * 60.0 / static_cast<double>(step_minutes));
    return static_cast<int>(steps);
}

//: The operations with every predecessor before its successors.
//
// A cycle has no starting operation, so it is refused with
// `MARKOV_ERROR_GRAPH`; a predecessor index outside the sequence is an
// argument error, caught before this runs.
int topological_order(const std::vector<Operation>& operations, std::vector<int>& order) {
    const int count = static_cast<int>(operations.size());
    std::vector<int> state(static_cast<std::size_t>(count), 0);  // 1 = on the path, 2 = done
    std::vector<std::pair<int, bool>> stack;
    order.clear();
    order.reserve(static_cast<std::size_t>(count));

    for (int start = 0; start < count; ++start) {
        if (state[static_cast<std::size_t>(start)] != 0) {
            continue;
        }
        stack.push_back({start, false});
        while (!stack.empty()) {
            const std::pair<int, bool> item = stack.back();
            stack.pop_back();
            const int node = item.first;
            const std::size_t index = static_cast<std::size_t>(node);

            if (item.second) {
                state[index] = 2;
                order.push_back(node);
                continue;
            }
            if (state[index] == 1) {
                return MARKOV_ERROR_GRAPH;  // the walk came back to itself
            }
            if (state[index] == 2) {
                continue;
            }
            state[index] = 1;
            stack.push_back({node, true});
            const int predecessor = operations[index].predecessor;
            if (predecessor >= 0) {
                if (state[static_cast<std::size_t>(predecessor)] == 1) {
                    return MARKOV_ERROR_GRAPH;
                }
                if (state[static_cast<std::size_t>(predecessor)] == 0) {
                    stack.push_back({predecessor, false});
                }
            }
        }
    }
    return MARKOV_OK;
}

//: Fill `year_month` and `steps_per_year` (365 days, non-leap).
void build_year_months(Model& model) {
    const int steps_per_day = 1440 / model.step_minutes;
    model.steps_per_year = 365 * steps_per_day;
    model.year_month.assign(static_cast<std::size_t>(model.steps_per_year), 1);

    std::size_t index = 0;
    for (int month = 0; month < kMonths; ++month) {
        for (int day = 0; day < kDaysPerMonth[month]; ++day) {
            for (int step = 0; step < steps_per_day; ++step) {
                model.year_month[index++] = static_cast<unsigned char>(month + 1);
            }
        }
    }
}

//: P(i_p -> j_q) of equation 6.1 for every linked pair (section 6.3.3).
//
// The counts are pooled per calendar month. A month where the predecessor was
// never in state i has no row of its own: the transition then falls back to the
// pooled record and, when the record holds no such state at all, to the
// successor's own workability in that month - the best that can be said when
// the record contains no sample of that combination.
void estimate_cross_transitions(Model& model,
                                const unsigned char* workable,
                                const int* month) {
    const int samples = model.n_samples;
    const int n_ops = model.n_ops;
    const std::size_t sample_count = static_cast<std::size_t>(samples);

    for (int op = 0; op < n_ops; ++op) {
        const std::size_t successor_index = static_cast<std::size_t>(op);
        const Operation& successor = model.operations[successor_index];
        const int parent = successor.predecessor;
        if (parent < 0) {
            continue;  // nothing precedes this operation: its own chain decides
        }

        const unsigned char* from =
            workable + static_cast<std::size_t>(parent) * sample_count;
        const unsigned char* to = workable + successor_index * sample_count;

        long long numerator[kMonths + 1][2][2] = {};
        long long denominator[kMonths + 1][2] = {};
        long long pooled[2][2] = {};
        long long pooled_denominator[2] = {};

        for (int sample = 0; sample < samples; ++sample) {
            const int m = month[sample];
            const int i = from[sample] != 0 ? 1 : 0;
            const int j = to[sample] != 0 ? 1 : 0;
            ++numerator[m][i][j];
            ++denominator[m][i];
            ++pooled[i][j];
            ++pooled_denominator[i];
        }

        CrossTransition& cross =
            model.cross[static_cast<std::size_t>(parent) * static_cast<std::size_t>(n_ops) +
                        successor_index];
        for (int m = 1; m <= kMonths; ++m) {
            for (int i = 0; i < 2; ++i) {
                if (denominator[m][i] > 0) {
                    const double count = static_cast<double>(denominator[m][i]);
                    cross.p[m - 1][i][1] = static_cast<double>(numerator[m][i][1]) / count;
                    cross.p[m - 1][i][0] = static_cast<double>(numerator[m][i][0]) / count;
                } else if (pooled_denominator[i] > 0) {
                    const double count = static_cast<double>(pooled_denominator[i]);
                    cross.p[m - 1][i][1] = static_cast<double>(pooled[i][1]) / count;
                    cross.p[m - 1][i][0] = static_cast<double>(pooled[i][0]) / count;
                } else {
                    cross.p[m - 1][i][1] = successor.pi1[m - 1];
                    cross.p[m - 1][i][0] = 1.0 - successor.pi1[m - 1];
                }
            }
        }
    }
}

//: The influence periods D of section 6.3.2, for every pair (predecessor,
//: descendant) of the sequence.
//
// A period starts at a 1 -> 0 transition of the first operation - its work
// stopped - and ends at the first 0 of the second one: that is how many
// timesteps the second operation must be workable because the first one just
// stopped. A second 1 -> 0 transition of the first operation inside the period
// means the two are not related over that stretch, so the period is discarded
// rather than cut short (section 6.3.2, figure 6.3).
void estimate_influence_periods(Model& model, const unsigned char* workable) {
    const int samples = model.n_samples;
    const int n_ops = model.n_ops;
    const std::size_t sample_count = static_cast<std::size_t>(samples);

    for (int op = 0; op < n_ops; ++op) {
        const std::size_t successor_index = static_cast<std::size_t>(op);
        const unsigned char* successor = workable + successor_index * sample_count;

        // Every ancestor of `op`: the predecessor chain walked back to its start.
        std::vector<int> ancestors;
        for (int parent = model.operations[successor_index].predecessor; parent >= 0;
             parent = model.operations[static_cast<std::size_t>(parent)].predecessor) {
            ancestors.push_back(parent);
        }

        for (int parent : ancestors) {
            const unsigned char* predecessor =
                workable + static_cast<std::size_t>(parent) * sample_count;
            std::vector<int>& periods =
                model.influence[static_cast<std::size_t>(parent) *
                                    static_cast<std::size_t>(n_ops) +
                                successor_index];
            periods.clear();
            for (int sample = 0; sample + 1 < samples; ++sample) {
                if (predecessor[sample] == 0 || predecessor[sample + 1] != 0) {
                    continue;  // not a 1 -> 0 transition of the first operation
                }
                const int start = sample + 1;
                for (int step = start; step < samples; ++step) {
                    if (successor[step] == 0) {
                        periods.push_back(step - start);
                        break;
                    }
                    if (predecessor[step] != 0 && step + 1 < samples &&
                        predecessor[step + 1] == 0) {
                        break;  // a second 1 -> 0: this start says nothing, discard it
                    }
                }
            }
            std::sort(periods.begin(), periods.end());
        }
    }
}

//: The joint four-state chain of a coupled pair (section 6.4.3, table 6.1).
//
// The state of the pair is `2 * (first workable) + (second workable)` - the four
// states table 6.1 lists - and the transitions are counted exactly like the
// single chains: per calendar month, with the pooled record as the fallback for a
// month that never held the state.
//
// A pair whose state [1 1] never occurs is refused with `MARKOV_ERROR_COUPLED`:
// the pair could never work, and a zero probability would turn "the record says
// nothing" into an endless wait instead of the finite answer the ECDF needs.
int estimate_coupled_pairs(Model& model, const unsigned char* workable, const int* month) {
    const int samples = model.n_samples;
    const int n_ops = model.n_ops;
    const std::size_t sample_count = static_cast<std::size_t>(samples);

    for (int op = 0; op < n_ops; ++op) {
        const std::size_t second_index = static_cast<std::size_t>(op);
        const Operation& second = model.operations[second_index];
        if (!second.coupled) {
            continue;
        }
        const int first = second.predecessor;
        const unsigned char* row_first =
            workable + static_cast<std::size_t>(first) * sample_count;
        const unsigned char* row_second = workable + second_index * sample_count;

        long long counts[kMonths + 1][4][4] = {};
        long long from_state[kMonths + 1][4] = {};
        long long frequency[kMonths + 1][4] = {};
        long long pooled[4][4] = {};
        long long pooled_from[4] = {};
        long long pooled_frequency[4] = {};
        bool ever[4] = {};

        for (int sample = 0; sample < samples; ++sample) {
            const int joint = (row_first[sample] != 0 ? 2 : 0) +
                              (row_second[sample] != 0 ? 1 : 0);
            const int m = month[sample];
            ++frequency[m][joint];
            ++pooled_frequency[joint];
            ever[joint] = true;
            if (sample == 0) {
                continue;  // the first sample has no state before it
            }
            const int previous = (row_first[sample - 1] != 0 ? 2 : 0) +
                                 (row_second[sample - 1] != 0 ? 1 : 0);
            ++counts[m][previous][joint];
            ++from_state[m][previous];
            ++pooled[previous][joint];
            ++pooled_from[previous];
        }

        if (!ever[3]) {
            return MARKOV_ERROR_COUPLED;  // [1 1] never happens: the pair cannot work
        }

        CoupledPair& pair = model.coupled[static_cast<std::size_t>(first)];
        pair.first = first;
        pair.second = op;

        long long pooled_samples = 0;
        for (int state = 0; state < 4; ++state) {
            pooled_samples += pooled_frequency[state];
        }
        for (int m = 1; m <= kMonths; ++m) {
            long long month_samples = 0;
            for (int state = 0; state < 4; ++state) {
                month_samples += frequency[m][state];
            }
            for (int state = 0; state < 4; ++state) {
                pair.pi[m - 1][state] =
                    month_samples > 0
                        ? static_cast<double>(frequency[m][state]) /
                              static_cast<double>(month_samples)
                        : static_cast<double>(pooled_frequency[state]) /
                              static_cast<double>(pooled_samples);
                // The month's own transitions, else the pooled record, else a row
                // of zeros: a state the record never visits cannot be entered.
                for (int to = 0; to < 4; ++to) {
                    if (from_state[m][state] > 0) {
                        pair.p[m - 1][state][to] =
                            static_cast<double>(counts[m][state][to]) /
                            static_cast<double>(from_state[m][state]);
                    } else if (pooled_from[state] > 0) {
                        pair.p[m - 1][state][to] =
                            static_cast<double>(pooled[state][to]) /
                            static_cast<double>(pooled_from[state]);
                    } else {
                        pair.p[m - 1][state][to] = 0.0;
                    }
                }
            }
        }
    }
    return MARKOV_OK;
}

}  // namespace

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
                   Model& model) {
    if (workable == nullptr || month == nullptr || duration_hours == nullptr ||
        mode == nullptr || suspend_hours == nullptr || resume_hours == nullptr ||
        predecessor == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    // `coupled` may be null: a caller without couplings has nothing to say here.
    if (n_ops < 1 || n_samples < 2) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (step_minutes < 1 || step_minutes > 1440 || 1440 % step_minutes != 0) {
        return MARKOV_ERROR_ARGUMENT;
    }

    model = Model();
    model.n_ops = n_ops;
    model.n_samples = n_samples;
    model.step_minutes = step_minutes;
    model.step_hours = static_cast<double>(step_minutes) / 60.0;
    model.operations.assign(static_cast<std::size_t>(n_ops), Operation());

    for (int op = 0; op < n_ops; ++op) {
        const std::size_t index = static_cast<std::size_t>(op);
        Operation& entry = model.operations[index];
        if (predecessor[op] < -1 || predecessor[op] >= n_ops || predecessor[op] == op) {
            return MARKOV_ERROR_ARGUMENT;
        }
        if (mode[op] != kUninterruptible && mode[op] != kContinuous) {
            return MARKOV_ERROR_ARGUMENT;
        }
        if (!std::isfinite(duration_hours[op]) || !(duration_hours[op] > 0.0)) {
            return MARKOV_ERROR_ARGUMENT;
        }
        if (!std::isfinite(suspend_hours[op]) || !std::isfinite(resume_hours[op]) ||
            suspend_hours[op] < 0.0 || resume_hours[op] < 0.0) {
            return MARKOV_ERROR_ARGUMENT;
        }
        entry.predecessor = predecessor[op];
        entry.mode = mode[op];
        if (coupled != nullptr) {
            if (coupled[op] != 0 && coupled[op] != 1) {
                return MARKOV_ERROR_ARGUMENT;
            }
            entry.coupled = coupled[op] != 0;
            if (entry.coupled && entry.predecessor < 0) {
                return MARKOV_ERROR_ARGUMENT;  // nothing to be coupled to
            }
        }
        entry.duration_steps = std::max(1, steps_for_hours(duration_hours[op], step_minutes));
        if (entry.mode == kContinuous) {
            entry.suspend_steps = steps_for_hours(suspend_hours[op], step_minutes);
            entry.resume_steps = steps_for_hours(resume_hours[op], step_minutes);
        }
    }

    const int status = topological_order(model.operations, model.order);
    if (status != MARKOV_OK) {
        return status;
    }

    const std::size_t pairs =
        static_cast<std::size_t>(n_ops) * static_cast<std::size_t>(n_ops);
    model.successors.assign(static_cast<std::size_t>(n_ops), {});
    model.cross.assign(pairs, CrossTransition());
    model.influence.assign(pairs, {});
    model.coupled.assign(static_cast<std::size_t>(n_ops), CoupledPair());
    for (int op = 0; op < n_ops; ++op) {
        const int parent = model.operations[static_cast<std::size_t>(op)].predecessor;
        if (parent >= 0) {
            model.successors[static_cast<std::size_t>(parent)].push_back(op);
        }
    }

    // -- the couplings the joint chain cannot express ------------------------
    //
    // One coupling is one four-state chain, so a second coupling through either
    // of its two operations has no chain of its own (it would need the three
    // operations' joint state), and the chain only counts runs of workable
    // timesteps, so both operations have to run in one go.
    for (int op = 0; op < n_ops; ++op) {
        const std::size_t index = static_cast<std::size_t>(op);
        const Operation& second = model.operations[index];
        if (!second.coupled) {
            continue;
        }
        const std::size_t first = static_cast<std::size_t>(second.predecessor);
        if (model.operations[first].coupled) {
            return MARKOV_ERROR_COUPLED_CHAIN;  // coupled to a coupled operation
        }
        if (second.mode != kUninterruptible ||
            model.operations[first].mode != kUninterruptible) {
            return MARKOV_ERROR_COUPLED_CHAIN;
        }
        int rivals = 0;
        for (int successor : model.successors[first]) {
            rivals += model.operations[static_cast<std::size_t>(successor)].coupled ? 1 : 0;
        }
        if (rivals != 1) {
            return MARKOV_ERROR_COUPLED_CHAIN;  // two operations start on the same finish
        }
    }

    // -- the monthly chain of every operation (section 6.2) -----------------
    for (int sample = 0; sample < n_samples; ++sample) {
        if (month[sample] < 1 || month[sample] > kMonths) {
            return MARKOV_ERROR_ARGUMENT;
        }
    }

    const std::size_t sample_count = static_cast<std::size_t>(n_samples);
    for (int op = 0; op < n_ops; ++op) {
        const std::size_t index = static_cast<std::size_t>(op);
        const unsigned char* row = workable + index * sample_count;
        long long samples_in_month[kMonths + 1] = {};
        long long workable_in_month[kMonths + 1] = {};
        long long from_one[kMonths + 1][2] = {};
        long long from_zero[kMonths + 1][2] = {};

        for (int sample = 0; sample < n_samples; ++sample) {
            const int m = month[sample];
            ++samples_in_month[m];
            workable_in_month[m] += row[sample] != 0 ? 1 : 0;
            if (sample == 0) {
                continue;
            }
            const int previous = row[sample - 1] != 0 ? 1 : 0;
            const int current = row[sample] != 0 ? 1 : 0;
            // The transition belongs to the month it lands in.
            if (previous == 1) {
                ++from_one[m][current];
            } else {
                ++from_zero[m][current];
            }
        }

        Operation& entry = model.operations[index];
        for (int m = 1; m <= kMonths; ++m) {
            const double samples_here = static_cast<double>(samples_in_month[m]);
            entry.pi1[m - 1] =
                samples_here > 0.0 ? static_cast<double>(workable_in_month[m]) / samples_here
                                   : 0.0;
            const double ones = static_cast<double>(from_one[m][0] + from_one[m][1]);
            const double zeros = static_cast<double>(from_zero[m][0] + from_zero[m][1]);
            entry.p11[m - 1] = ones > 0.0 ? static_cast<double>(from_one[m][1]) / ones : 0.0;
            entry.p01[m - 1] = zeros > 0.0 ? static_cast<double>(from_zero[m][1]) / zeros : 0.0;
        }
    }

    estimate_cross_transitions(model, workable, month);
    estimate_influence_periods(model, workable);
    const int coupled_status = estimate_coupled_pairs(model, workable, month);
    if (coupled_status != MARKOV_OK) {
        return coupled_status;
    }

    build_year_months(model);
    return MARKOV_OK;
}

}  // namespace markov
