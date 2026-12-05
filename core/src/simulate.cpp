// simulate.cpp - The linked simulation loop of the thesis (figure 6.12).
//
// One simulated year is one walk through the sequence: the first operation
// starts on the chosen date, every other one the timestep after its
// predecessor finished, and the year ends when the last operation is done.
// The loop below is the whole model - there is no second loop anywhere - and
// every case of section 6.3 is one branch of it:
//
//   1. an influence period still running forces the symbol to 1 (section 6.3.2);
//   2. the first symbol outside a period follows the predecessor's last state
//      through the cross-transition of equation 6.1 (section 6.3.3);
//   3. every later symbol comes from the operation's own monthly chain,
//      P01 / P11 (section 6.2);
//   4. when an operation finishes, the influence period of every operation
//      that follows it is drawn from the empirical distribution of D and
//      becomes a deadline in project time; the latest deadline wins where two
//      overlap (section 6.3.2);
//   5. a coupled pair is one walk through the joint four-state chain of the two
//      operations (section 6.4.3, table 6.1): the second one starts the timestep
//      the first one ends, so a stop rolls both back to the start of the pair's
//      wait, and the pair's wait is downtime of the first operation.
//
// A period is a window on the *project*, not a budget of the successor: it
// starts when the predecessor stops and elapses with the clock, so a period
// drawn for a distant descendant may already be over by the time that
// descendant starts - "the influence period of D(A, D) had finished" in
// step 6 of the example of section 6.3.4 - and then only the cross-transition
// of equation 6.1 is left.
//
// The downtime of an operation is the time from the moment it was ready until
// it finished, minus the work it needed: the hours it could not work. It is
// NaN when the operation did not finish inside the cap (ten years), which is
// how Table 4.3 marks a censored year.
#include "internal.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <random>

namespace markov {
namespace {

//: A year that has not finished in ten years of simulated weather is censored:
//: the model has no answer for it, and the ECDF must not invent one.
constexpr int kCapYears = 10;

//: The random stream of one run, with the two draws the model needs: a coin
//: for a transition of a given probability, and a uniform for a quantile.
class Stream {
public:
    explicit Stream(std::uint32_t seed) : engine_(seed) {}

    //: True with probability `probability`. 0 and 1 are exact, so a record
    //: without weather variability gives a deterministic run.
    bool draw(double probability) {
        if (probability <= 0.0) {
            return false;
        }
        if (probability >= 1.0) {
            return true;
        }
        return unit_(engine_) < probability;
    }

    double uniform() { return unit_(engine_); }

private:
    std::mt19937 engine_;
    std::uniform_real_distribution<double> unit_{0.0, 1.0};
};

//: What one walk of a coupled pair produced.
struct PairWalk {
    bool finished = false;
    long long elapsed = 0;  // from the pair's first timestep to its finish
    long long steps = 0;    // timesteps the walk cost, for the run's statistics
};

//: A joint state drawn from four probabilities. The last state with a non-zero
//: probability absorbs the rounding tail, so a row that sums to slightly less
//: than one never draws an impossible state.
int draw_joint(Stream& stream, const double (&row)[4]) {
    const double u = stream.uniform();
    double cumulative = 0.0;
    int last = 0;
    for (int state = 0; state < 4; ++state) {
        if (row[state] > 0.0) {
            last = state;
            cumulative += row[state];
            if (u < cumulative) {
                return state;
            }
        }
    }
    return last;
}

//: (5) The coupled pair of section 6.4.3: one walk through its joint chain.
//
// The pair is in one of the four joint states of table 6.1 at every timestep. The
// first operation works while the pair is in [1 0] or [1 1]; once its work is
// done, the second one takes over, and because nothing may follow the first one's
// finish but the second one's start, a stop in that stretch rolls both back to the
// start of the pair's wait. The pair is finished when the second operation has
// worked its own duration.
PairWalk walk_pair(const Model& model,
                   const CoupledPair& pair,
                   long long begin,
                   long long limit,
                   int linked,
                   Stream& stream,
                   std::vector<long long>& forced_until,
                   std::vector<int>& last_symbol,
                   const RunTotals& totals) {
    const std::size_t first_index = static_cast<std::size_t>(pair.first);
    const std::size_t second_index = static_cast<std::size_t>(pair.second);
    const Operation& head = model.operations[first_index];
    const Operation& tail = model.operations[second_index];

    PairWalk walk;
    long long step = begin;
    int state = -1;
    bool first_symbol = true;
    bool head_done = false;  // the first operation's work is finished
    int head_run = 0;        // consecutive workable steps of the first operation
    int tail_run = 0;        // consecutive workable steps of the second one
    int head_wait = 0;
    int tail_wait = 0;

    while (step <= limit) {
        const int month =
            model.year_month[static_cast<std::size_t>(step % model.steps_per_year)];
        int joint;
        if (first_symbol) {
            // The pair's first joint state follows the joint frequencies of the
            // month: equation 6.1 describes a successor's first symbol alone and
            // cannot say what the other operation is doing at the same instant.
            joint = draw_joint(stream, pair.pi[month - 1]);
            first_symbol = false;
        } else {
            joint = draw_joint(stream, pair.p[month - 1][state]);
        }
        if (linked != 0) {
            // (1) an influence period of either operation is still running
            if (step <= forced_until[first_index]) {
                joint |= 2;
            }
            if (step <= forced_until[second_index]) {
                joint |= 1;
            }
        }
        state = joint;
        const int head_workable = (joint >> 1) & 1;
        const int tail_workable = joint & 1;
        last_symbol[first_index] = head_workable;
        last_symbol[second_index] = tail_workable;

        const std::size_t slot_first = first_index * static_cast<std::size_t>(kMonths) +
                                       static_cast<std::size_t>(month - 1);
        const std::size_t slot_second = second_index * static_cast<std::size_t>(kMonths) +
                                        static_cast<std::size_t>(month - 1);
        if (totals.monthly_steps != nullptr) {
            totals.monthly_steps[slot_first] += 1.0;
            totals.monthly_steps[slot_second] += 1.0;
        }
        if (totals.monthly_work != nullptr) {
            totals.monthly_work[slot_first] += static_cast<double>(head_workable);
            totals.monthly_work[slot_second] += static_cast<double>(tail_workable);
        }

        // The first operation works until its own duration is in; the second one
        // starts the timestep after the first one ends, and any stop that tears the
        // two apart rolls both back to the start of the pair's wait.
        if (!head_done) {
            head_run = head_workable != 0 ? head_run + 1 : 0;
            head_done = head_run >= head.duration_steps;
        } else if (head_workable != 0 && tail_workable != 0) {
            ++tail_run;
        } else {
            head_done = false;
            tail_run = 0;
            head_run = head_workable != 0 ? 1 : 0;
        }

        head_wait = head_done || head_workable != 0 ? 0 : head_wait + 1;
        tail_wait = head_done && tail_workable != 0 ? 0 : tail_wait + 1;
        if (totals.monthly_wait_sum != nullptr) {
            totals.monthly_wait_sum[slot_first] += static_cast<double>(head_wait);
            totals.monthly_wait_square[slot_first] +=
                static_cast<double>(head_wait) * static_cast<double>(head_wait);
            totals.monthly_wait_sum[slot_second] += static_cast<double>(tail_wait);
            totals.monthly_wait_square[slot_second] +=
                static_cast<double>(tail_wait) * static_cast<double>(tail_wait);
        }

        ++walk.steps;
        walk.elapsed = step - begin + 1;
        if (head_done && tail_run >= tail.duration_steps) {
            walk.finished = true;
            break;
        }
        ++step;
    }
    return walk;
}

}  // namespace

void simulate_years(const Model& model,
                    int n_years,
                    int start_step,
                    std::uint32_t seed,
                    int linked,
                    const RunTotals& totals,
                    RunStats& stats) {
    const int n_ops = model.n_ops;
    const double step_hours = model.step_hours;
    const long long cap_steps = static_cast<long long>(kCapYears) * model.steps_per_year;
    const double nan = std::numeric_limits<double>::quiet_NaN();

    Stream stream(seed == 0 ? static_cast<std::uint32_t>(std::random_device{}()) : seed);

    //: Absolute timestep until which every operation is forced workable, -1
    //: for "no period". Kept as a deadline rather than a countdown so a period
    //: runs out while the operation it was drawn for is still waiting.
    std::vector<long long> forced_until(static_cast<std::size_t>(n_ops), -1);
    std::vector<int> last_symbol(static_cast<std::size_t>(n_ops), -1);
    std::vector<long long> finish(static_cast<std::size_t>(n_ops), 0);

    // (4) The operations that follow `finished_op` get an influence period, as a
    // deadline in project time: the period starts at the finish and elapses with
    // the clock, whether or not its successor has begun (section 6.3.2). Both
    // operations of a coupled pair hand their periods over the same way.
    const auto hand_over = [&](int finished_op, long long stopped_at) {
        if (linked == 0) {
            return;
        }
        for (int successor = 0; successor < n_ops; ++successor) {
            const std::vector<int>& periods =
                model.influence[static_cast<std::size_t>(finished_op) *
                                    static_cast<std::size_t>(n_ops) +
                                static_cast<std::size_t>(successor)];
            if (periods.empty()) {
                continue;
            }
            // Inverse-CDF sample of the sorted values: the uniform draw walks them
            // from the largest to the smallest, so a pair with a single period
            // always gets it.
            const double u = 1.0 - stream.uniform();
            const double scaled = u * static_cast<double>(periods.size());
            const std::size_t position =
                scaled >= static_cast<double>(periods.size())
                    ? periods.size() - 1
                    : static_cast<std::size_t>(scaled);
            const long long deadline = stopped_at + periods[position];
            long long& target = forced_until[static_cast<std::size_t>(successor)];
            if (deadline > target) {
                target = deadline;  // the longest overlapping period wins
            }
        }
    };

    for (int year = 0; year < n_years; ++year) {
        std::fill(forced_until.begin(), forced_until.end(), -1);
        std::fill(last_symbol.begin(), last_symbol.end(), -1);
        std::fill(finish.begin(), finish.end(), 0);

        bool censored = false;
        double total = 0.0;
        long long last_finish = start_step;

        for (int op : model.order) {
            const std::size_t op_index = static_cast<std::size_t>(op);
            const Operation& operation = model.operations[op_index];
            if (operation.coupled) {
                continue;  // it runs as the second half of its pair
            }

            const long long begin =
                operation.predecessor < 0
                    ? static_cast<long long>(start_step)
                    : finish[static_cast<std::size_t>(operation.predecessor)] + 1;
            const long long limit = begin + cap_steps;

            const CoupledPair& pair = model.coupled[op_index];
            if (pair.first == op) {
                // (5) a coupled pair: the two operations are one walk through the
                // joint four-state chain of section 6.4.3 (table 6.1), so they
                // cannot be run one after the other by the loop below.
                const PairWalk walk = walk_pair(model, pair, begin, limit, linked, stream,
                                                forced_until, last_symbol, totals);
                stats.steps += walk.steps;
                if (!walk.finished) {
                    censored = true;  // the year gives no answer; stop walking it
                    break;
                }
                const std::size_t tail_index = static_cast<std::size_t>(pair.second);
                const long long done = begin + walk.elapsed - 1;
                finish[op_index] = done;
                finish[tail_index] = done;
                if (done > last_finish) {
                    last_finish = done;
                }
                // The pair's downtime is the wait the first operation paid for both:
                // the second one starts the timestep the first one ends, so none of
                // the wait is its own and its curve stays flat.
                const double work = static_cast<double>(
                    operation.duration_steps + model.operations[tail_index].duration_steps);
                const double downtime =
                    static_cast<double>(walk.elapsed) * step_hours - work * step_hours;
                const std::size_t year_base =
                    static_cast<std::size_t>(year) * static_cast<std::size_t>(n_ops);
                totals.downtime[year_base + op_index] = downtime;
                totals.downtime[year_base + tail_index] = 0.0;
                total += downtime;
                hand_over(op, done);
                hand_over(pair.second, done);
                continue;
            }

            long long step = begin;
            int state = -1;  // the last symbol of this operation
            bool first_symbol = true;
            int consecutive = 0;  // uninterruptible: the run of 1s so far
            int work_done = 0;    // continuous: the work collected so far
            int suspend_left = 0;
            int resume_left = 0;
            int waiting = 0;  // timesteps since the operation last worked
            bool finished = false;
            long long elapsed = 0;

            while (step <= limit) {
                const int month =
                    model.year_month[static_cast<std::size_t>(step % model.steps_per_year)];
                int symbol;
                if (linked != 0 && step <= forced_until[op_index]) {
                    // (1) the influence period of a predecessor is still running
                    symbol = 1;
                } else if (first_symbol) {
                    if (operation.predecessor < 0) {
                        // (3) the operation starts the project: its own chain
                        symbol = stream.draw(operation.pi1[month - 1]) ? 1 : 0;
                    } else {
                        // (2) cross-transition of equation 6.1
                        const int from =
                            last_symbol[static_cast<std::size_t>(operation.predecessor)];
                        const CrossTransition& cross =
                            model.cross[static_cast<std::size_t>(operation.predecessor) *
                                            static_cast<std::size_t>(n_ops) +
                                        op_index];
                        symbol =
                            stream.draw(cross.p[month - 1][from < 0 ? 1 : from][1]) ? 1 : 0;
                    }
                    first_symbol = false;
                } else {
                    const double probability =
                        state == 1 ? operation.p11[month - 1] : operation.p01[month - 1];
                    symbol = stream.draw(probability) ? 1 : 0;
                }

                state = symbol;
                last_symbol[op_index] = symbol;
                const std::size_t slot = op_index * static_cast<std::size_t>(kMonths) +
                                         static_cast<std::size_t>(month - 1);
                if (totals.monthly_steps != nullptr) {
                    totals.monthly_steps[slot] += 1.0;
                }
                if (totals.monthly_work != nullptr && symbol == 1) {
                    totals.monthly_work[slot] += 1.0;
                }

                bool productive = false;
                bool complete = false;
                if (operation.mode == kContinuous) {
                    if (suspend_left > 0) {
                        if (symbol == 1) {
                            --suspend_left;  // securing the stop takes workable hours
                        }
                    } else if (resume_left > 0) {
                        if (symbol == 1) {
                            --resume_left;  // and so does getting going again
                        }
                    } else if (symbol == 1) {
                        ++work_done;
                        productive = true;
                    } else if (work_done > 0) {
                        suspend_left = operation.suspend_steps;
                        resume_left = operation.resume_steps;
                    }
                    complete = work_done >= operation.duration_steps;
                } else {
                    consecutive = symbol == 1 ? consecutive + 1 : 0;
                    productive = symbol == 1;
                    complete = consecutive >= operation.duration_steps;
                }

                waiting = productive ? 0 : waiting + 1;
                if (totals.monthly_wait_sum != nullptr) {
                    totals.monthly_wait_sum[slot] += static_cast<double>(waiting);
                    totals.monthly_wait_square[slot] +=
                        static_cast<double>(waiting) * static_cast<double>(waiting);
                }
                ++stats.steps;
                elapsed = step - begin + 1;
                if (complete) {
                    finished = true;
                    break;
                }
                ++step;
            }

            if (!finished) {
                censored = true;  // the year gives no answer; stop walking it
                break;
            }

            finish[op_index] = begin + elapsed - 1;
            if (finish[op_index] > last_finish) {
                last_finish = finish[op_index];
            }
            const double downtime =
                static_cast<double>(elapsed - operation.duration_steps) * step_hours;
            totals.downtime[static_cast<std::size_t>(year) *
                                 static_cast<std::size_t>(n_ops) +
                             op_index] = downtime;
            total += downtime;

            // (4) the operations that follow this one get their influence period
            hand_over(op, finish[op_index]);
        }

        if (censored) {
            for (int op = 0; op < n_ops; ++op) {
                totals.downtime[static_cast<std::size_t>(year) *
                                     static_cast<std::size_t>(n_ops) +
                                 static_cast<std::size_t>(op)] = nan;
            }
            totals.total[year] = nan;
            totals.project[year] = nan;
            ++stats.censored;
        } else {
            totals.total[year] = total;
            totals.project[year] =
                static_cast<double>(last_finish - start_step + 1) * step_hours;
        }
    }
}

}  // namespace markov
