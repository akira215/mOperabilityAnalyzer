// api.cpp - The C ABI of markov.h: argument checking, buffers, and the
// downtime table of section 4.4.
//
// This translation unit is the only place that talks to C. It keeps the model
// opaque, turns the internal `std::vector`s into the caller's arrays and
// computes the empirical distribution with its confidence band; the model
// itself lives in model.cpp and the simulation in simulate.cpp.
#include "markov.h"

#include "internal.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <limits>
#include <new>
#include <vector>

//: The opaque handle the ABI hands out: one estimated model, nothing else.
struct markov_model {
    markov::Model data;
};

namespace {

constexpr int kDaysPerMonth[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
constexpr int kReportSize = 8;

void clear_report(int* report) {
    if (report == nullptr) {
        return;
    }
    for (int index = 0; index < kReportSize; ++index) {
        report[index] = 0;
    }
}

int elapsed_milliseconds(std::chrono::steady_clock::time_point started) {
    const auto duration = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - started);
    const long long value = static_cast<long long>(duration.count());
    return value > std::numeric_limits<int>::max()
               ? std::numeric_limits<int>::max()
               : static_cast<int>(value);
}

}  // namespace

extern "C" MARKOV_CORE_API const char* markov_version(void) {
    return "thesis-6.4/1.1";
}

extern "C" MARKOV_CORE_API int markov_prepare(const unsigned char* workable,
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
                                              int* report) {
    clear_report(report);
    if (out_model == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    *out_model = nullptr;

    const auto started = std::chrono::steady_clock::now();
    markov_model* handle = nullptr;
    try {
        handle = new markov_model();
        const int status = markov::estimate_model(workable, n_ops, n_samples, month,
                                                  step_minutes, duration_hours, mode,
                                                  suspend_hours, resume_hours, predecessor,
                                                  coupled, handle->data);
        if (status != MARKOV_OK) {
            delete handle;
            return status;
        }
    } catch (const std::bad_alloc&) {
        delete handle;
        return MARKOV_ERROR_ALLOCATION;
    }

    if (report != nullptr) {
        report[0] = elapsed_milliseconds(started);
        report[1] = handle->data.n_ops;
        report[2] = handle->data.n_samples;
        report[3] = handle->data.steps_per_year;
        report[4] = static_cast<int>(handle->data.order.size());
        int pairs = 0;
        for (const markov::CoupledPair& pair : handle->data.coupled) {
            pairs += pair.first >= 0 ? 1 : 0;
        }
        report[5] = pairs;
    }
    *out_model = handle;
    return MARKOV_OK;
}

extern "C" MARKOV_CORE_API int markov_start_step(int month,
                                                 int day,
                                                 int hour,
                                                 int step_minutes,
                                                 int* out_step) {
    if (out_step == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (step_minutes < 1 || step_minutes > 1440 || 1440 % step_minutes != 0) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (month < 1 || month > 12) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (day < 1 || day > kDaysPerMonth[month - 1]) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (hour < 0 || hour > 23) {
        return MARKOV_ERROR_ARGUMENT;
    }

    const int steps_per_day = 1440 / step_minutes;
    long long days = 0;
    for (int index = 0; index < month - 1; ++index) {
        days += kDaysPerMonth[index];
    }
    days += day - 1;
    // The hour is rounded down to the timestep it falls in (a 3 h step starts
    // at 00:00, 03:00, ... - asking for 05:00 gives the 03:00 step).
    const int step = static_cast<int>(days * steps_per_day +
                                      static_cast<long long>(hour) * steps_per_day / 24);
    if (step < 0 || step >= 365 * steps_per_day) {
        return MARKOV_ERROR_ARGUMENT;
    }
    *out_step = step;
    return MARKOV_OK;
}

extern "C" MARKOV_CORE_API int markov_run(const markov_model* model,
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
                                          int* report) {
    clear_report(report);
    if (model == nullptr) {
        return MARKOV_ERROR_MODEL;
    }
    const markov::Model& data = model->data;
    if (n_years < 1) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (start_step < 0 || start_step >= data.steps_per_year) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (downtime_hours == nullptr || total_downtime == nullptr ||
        project_hours == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }

    const std::size_t slots = static_cast<std::size_t>(data.n_ops) *
                              static_cast<std::size_t>(markov::kMonths);
    const bool want_monthly = monthly_waiting_mean != nullptr ||
                              monthly_waiting_sd != nullptr ||
                              monthly_workability != nullptr;

    markov::RunStats stats;
    const auto started = std::chrono::steady_clock::now();
    try {
        std::vector<double> wait_sum(want_monthly ? slots : 0, 0.0);
        std::vector<double> wait_square(want_monthly ? slots : 0, 0.0);
        std::vector<double> observed(want_monthly ? slots : 0, 0.0);
        std::vector<double> workable(want_monthly ? slots : 0, 0.0);

        markov::RunTotals totals;
        totals.downtime = downtime_hours;
        totals.total = total_downtime;
        totals.project = project_hours;
        if (want_monthly) {
            totals.monthly_wait_sum = wait_sum.data();
            totals.monthly_wait_square = wait_square.data();
            totals.monthly_steps = observed.data();
            totals.monthly_work = workable.data();
        }

        markov::simulate_years(data, n_years, start_step,
                               static_cast<std::uint32_t>(seed), linked, totals, stats);

        for (std::size_t slot = 0; slot < slots; ++slot) {
            const double count = observed[slot];
            const double mean = count > 0.0 ? wait_sum[slot] / count : 0.0;
            double variance = count > 0.0 ? wait_square[slot] / count - mean * mean : 0.0;
            if (variance < 0.0) {
                variance = 0.0;  // a rounding step, never a real one
            }
            if (monthly_waiting_mean != nullptr) {
                monthly_waiting_mean[slot] = mean;
            }
            if (monthly_waiting_sd != nullptr) {
                monthly_waiting_sd[slot] = std::sqrt(variance);
            }
            if (monthly_workability != nullptr) {
                monthly_workability[slot] = count > 0.0 ? workable[slot] / count : 0.0;
            }
        }
    } catch (const std::bad_alloc&) {
        return MARKOV_ERROR_ALLOCATION;
    }

    if (report != nullptr) {
        report[0] = elapsed_milliseconds(started);
        report[1] = stats.censored;
        report[2] = stats.steps > std::numeric_limits<int>::max()
                        ? std::numeric_limits<int>::max()
                        : static_cast<int>(stats.steps);
        report[3] = data.n_ops;
        report[4] = data.steps_per_year;
    }
    return MARKOV_OK;
}

extern "C" MARKOV_CORE_API int markov_ecdf_table(const double* samples,
                                                 int n,
                                                 double step_hours,
                                                 double alpha,
                                                 int tight,
                                                 int max_rows,
                                                 double* downtime,
                                                 double* probability,
                                                 double* lower,
                                                 double* upper) {
    if (samples == nullptr || n < 1) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (!std::isfinite(step_hours) || !(step_hours > 0.0)) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (!std::isfinite(alpha) || !(alpha > 0.0) || !(alpha < 1.0)) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (downtime == nullptr || probability == nullptr || lower == nullptr ||
        upper == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }

    std::vector<double> finite;
    finite.reserve(static_cast<std::size_t>(n));
    double maximum = 0.0;
    for (int index = 0; index < n; ++index) {
        const double value = samples[index];
        if (!std::isfinite(value)) {
            continue;  // a censored year is not a sample of the downtime
        }
        finite.push_back(value);
        if (value > maximum) {
            maximum = value;
        }
    }
    const int count = static_cast<int>(finite.size());
    if (count == 0) {
        return MARKOV_ERROR_ARGUMENT;
    }
    std::sort(finite.begin(), finite.end());

    // The grid stops on the first row above the largest sample, so the last row
    // always has F = 1 - a table that stops short would hide the tail.
    long long last_row = static_cast<long long>(std::ceil(maximum / step_hours - 1e-12));
    if (last_row < 0) {
        last_row = 0;
    }
    if (static_cast<double>(last_row) * step_hours <= maximum) {
        ++last_row;
    }
    const long long rows = last_row + 1;
    if (rows > static_cast<long long>(max_rows)) {
        return static_cast<int>(std::min<long long>(rows, std::numeric_limits<int>::max()));
    }

    // Equation 4.3 keeps the plain DKW bound; Massart's tightened form is the
    // same expression with 2n in the denominator, the sharper choice on the
    // small samples the thesis works with.
    const double epsilon =
        tight != 0
            ? std::sqrt(std::log(2.0 / alpha) / (2.0 * static_cast<double>(count)))
            : std::sqrt(std::log(2.0 / alpha) / static_cast<double>(count));

    std::size_t cursor = 0;
    for (long long row = 0; row < rows; ++row) {
        const double value = static_cast<double>(row) * step_hours;
        const double tolerance = 1e-9 * (1.0 + std::fabs(value));
        while (cursor < finite.size() && finite[cursor] <= value + tolerance) {
            ++cursor;
        }
        const double fraction = static_cast<double>(cursor) / static_cast<double>(count);
        downtime[row] = value;
        probability[row] = fraction;
        lower[row] = std::max(0.0, fraction - epsilon);
        upper[row] = std::min(1.0, fraction + epsilon);
    }
    return static_cast<int>(rows);
}

extern "C" MARKOV_CORE_API int markov_monthly(const markov_model* model,
                                              int op,
                                              double* pi1,
                                              double* p01,
                                              double* p11) {
    if (model == nullptr) {
        return MARKOV_ERROR_MODEL;
    }
    if (op < 0 || op >= model->data.n_ops) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (pi1 == nullptr || p01 == nullptr || p11 == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    const markov::Operation& operation =
        model->data.operations[static_cast<std::size_t>(op)];
    for (int month = 0; month < markov::kMonths; ++month) {
        pi1[month] = operation.pi1[month];
        p01[month] = operation.p01[month];
        p11[month] = operation.p11[month];
    }
    return markov::kMonths;
}

extern "C" MARKOV_CORE_API int markov_cross(const markov_model* model,
                                            int from_op,
                                            int to_op,
                                            double* probabilities) {
    if (model == nullptr) {
        return MARKOV_ERROR_MODEL;
    }
    const markov::Model& data = model->data;
    if (from_op < 0 || from_op >= data.n_ops || to_op < 0 || to_op >= data.n_ops) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (probabilities == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (data.operations[static_cast<std::size_t>(to_op)].predecessor != from_op) {
        return MARKOV_ERROR_ARGUMENT;  // the pair has no cross-transition at all
    }
    const markov::CrossTransition& cross =
        data.cross[static_cast<std::size_t>(from_op) *
                       static_cast<std::size_t>(data.n_ops) +
                   static_cast<std::size_t>(to_op)];
    for (int month = 0; month < markov::kMonths; ++month) {
        for (int from = 0; from < 2; ++from) {
            for (int to = 0; to < 2; ++to) {
                probabilities[(month * 2 + from) * 2 + to] = cross.p[month][from][to];
            }
        }
    }
    return markov::kMonths * 4;
}

extern "C" MARKOV_CORE_API int markov_coupled(const markov_model* model,
                                              int from_op,
                                              int to_op,
                                              double* probabilities,
                                              double* initial) {
    if (model == nullptr) {
        return MARKOV_ERROR_MODEL;
    }
    const markov::Model& data = model->data;
    if (from_op < 0 || from_op >= data.n_ops || to_op < 0 || to_op >= data.n_ops) {
        return MARKOV_ERROR_ARGUMENT;
    }
    if (probabilities == nullptr) {
        return MARKOV_ERROR_ARGUMENT;
    }
    const markov::CoupledPair& pair =
        data.coupled[static_cast<std::size_t>(from_op)];
    if (pair.first != from_op || pair.second != to_op) {
        return MARKOV_ERROR_ARGUMENT;  // the sequence does not couple the pair
    }
    for (int month = 0; month < markov::kMonths; ++month) {
        for (int from = 0; from < 4; ++from) {
            for (int to = 0; to < 4; ++to) {
                probabilities[(month * 4 + from) * 4 + to] = pair.p[month][from][to];
            }
        }
        if (initial != nullptr) {
            for (int state = 0; state < 4; ++state) {
                initial[month * 4 + state] = pair.pi[month][state];
            }
        }
    }
    return markov::kMonths * 16;
}

extern "C" MARKOV_CORE_API int markov_influence(const markov_model* model,
                                                int from_op,
                                                int to_op,
                                                int* values,
                                                int capacity) {
    if (model == nullptr) {
        return MARKOV_ERROR_MODEL;
    }
    const markov::Model& data = model->data;
    if (from_op < 0 || from_op >= data.n_ops || to_op < 0 || to_op >= data.n_ops) {
        return MARKOV_ERROR_ARGUMENT;
    }
    const std::vector<int>& periods =
        data.influence[static_cast<std::size_t>(from_op) *
                           static_cast<std::size_t>(data.n_ops) +
                       static_cast<std::size_t>(to_op)];
    const int count = static_cast<int>(periods.size());
    if (values == nullptr || capacity < count) {
        return count;  // the caller asked how much room it needs
    }
    for (int index = 0; index < count; ++index) {
        values[index] = periods[static_cast<std::size_t>(index)];
    }
    return count;
}

extern "C" MARKOV_CORE_API void markov_free(markov_model* model) {
    delete model;
}
