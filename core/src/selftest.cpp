// selftest.cpp - Console assertion suite for the linked Markov core.
//
// Build with CMake and run `markov_selftest`: it prints what it checks and
// returns non-zero when any of it fails, so a build server notices a core that
// no longer matches the model. The records below are synthetic but not
// arbitrary - each one makes the model deterministic, so the expected numbers
// are the ones the thesis's rules give by hand.
#include "markov.h"

#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

namespace {

int failures = 0;

void check(bool condition, const std::string& what) {
    std::printf("%s %s\n", condition ? "ok  " : "FAIL", what.c_str());
    if (!condition) {
        ++failures;
    }
}

void check_close(double actual, double expected, double tolerance,
                 const std::string& what) {
    const bool close = std::fabs(actual - expected) <= tolerance;
    std::printf("%s %s (got %.6f, expected %.6f)\n", close ? "ok  " : "FAIL",
                what.c_str(), actual, expected);
    if (!close) {
        ++failures;
    }
}

//: The calendar month (1..12) of every hour of a 365-day year.
std::vector<int> year_months() {
    const int days[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    std::vector<int> months;
    months.reserve(8760);
    for (int month = 0; month < 12; ++month) {
        for (int day = 0; day < days[month]; ++day) {
            for (int hour = 0; hour < 24; ++hour) {
                months.push_back(month + 1);
            }
        }
    }
    return months;
}

//: A record that is workable except in the months `broken` marks - one storm
//: per operation, so every chain of the model is deterministic.
std::vector<unsigned char> record(const std::vector<int>& months,
                                  const std::vector<int>& broken) {
    std::vector<unsigned char> workable(months.size(), 1);
    for (std::size_t sample = 0; sample < months.size(); ++sample) {
        for (int month : broken) {
            if (months[sample] == month) {
                workable[sample] = 0;
            }
        }
    }
    return workable;
}

}  // namespace

int main() {
    std::printf("markov core %s\n", markov_version());

    const std::vector<int> months = year_months();
    const int samples = static_cast<int>(months.size());

    // -- the ABI's date arithmetic ----------------------------------------
    int step = -1;
    check(markov_start_step(1, 1, 0, 60, &step) == MARKOV_OK && step == 0,
          "1 January 00:00 is timestep 0");
    check(markov_start_step(2, 1, 0, 60, &step) == MARKOV_OK && step == 744,
          "1 February 00:00 is timestep 744");
    check(markov_start_step(12, 31, 23, 60, &step) == MARKOV_OK && step == 8759,
          "31 December 23:00 is the last timestep of the year");
    check(markov_start_step(2, 30, 0, 60, &step) == MARKOV_ERROR_ARGUMENT,
          "30 February is refused");
    check(markov_start_step(1, 1, 0, 60, nullptr) == MARKOV_ERROR_ARGUMENT,
          "a missing output is refused");

    // -- one operation, one storm ------------------------------------------
    // Workable all year except February, and long enough (all of January plus
    // three hours) that the storm is the only thing it waits for.
    const std::vector<unsigned char> solo = record(months, {2});
    double duration = 744.0 + 3.0;
    const int one_mode = 0;
    double no_suspend = 0.0;
    int first = -1;
    int report[8] = {};

    markov_model* model = nullptr;
    int status = markov_prepare(solo.data(), 1, samples, months.data(), 60, &duration,
                                &one_mode, &no_suspend, &no_suspend, &first, nullptr, &model,
                                report);
    check(status == MARKOV_OK && model != nullptr, "one operation prepares");
    check(status == MARKOV_OK && report[3] == 8760, "a year is 8760 hourly timesteps");

    double pi1[12];
    double p01[12];
    double p11[12];
    check(markov_monthly(model, 0, pi1, p01, p11) == 12, "the monthly chain comes out");
    check_close(pi1[0], 1.0, 1e-12, "January is workable throughout");
    check_close(pi1[1], 0.0, 1e-12, "February is not workable");
    check_close(p11[1], 0.0, 1e-12, "P11 of February: a 1 goes to 0");
    check_close(p01[1], 0.0, 1e-12, "P01 of February: a 0 stays 0");
    check_close(p01[2], 1.0, 1e-12, "P01 of March: the next 0 becomes a 1");

    const int years = 5;
    std::vector<double> downtime(static_cast<std::size_t>(years), 0.0);
    std::vector<double> total(static_cast<std::size_t>(years), 0.0);
    std::vector<double> project(static_cast<std::size_t>(years), 0.0);
    status = markov_run(model, years, 0, 12345u, 1, downtime.data(), total.data(),
                        project.data(), nullptr, nullptr, nullptr, report);
    check(status == MARKOV_OK, "the run succeeds");
    check(report[1] == 0, "every year finishes");
    // 747 hours have to be worked in one go, and no single month has that many:
    // January gives 744 and February stops the run, so the operation cannot
    // finish before 1 April 02:00 - it waits out February and March.
    check_close(total[0], 1416.0, 1e-9, "the operation waits out February and March");
    check_close(project[0], 744.0 + 672.0 + 744.0 + 3.0, 1e-9, "the project runs 2163 h");
    check_close(total[4], total[0], 0.0, "a deterministic record gives the same year");

    std::vector<double> again(static_cast<std::size_t>(years), 0.0);
    markov_run(model, years, 0, 12345u, 1, again.data(), total.data(), project.data(),
               nullptr, nullptr, nullptr, nullptr);
    check(again == downtime, "the same seed gives the same samples");

    // -- the downtime table of section 4.4 ---------------------------------
    double scratch = 0.0;
    const int rows = markov_ecdf_table(downtime.data(), years, 1.0, 0.05, 0, 0, &scratch,
                                       &scratch, &scratch, &scratch);
    check(rows == 1418, "the table asks for one row per hour up to the top");
    std::vector<double> heights(static_cast<std::size_t>(rows), 0.0);
    std::vector<double> probability(static_cast<std::size_t>(rows), 0.0);
    std::vector<double> lower(static_cast<std::size_t>(rows), 0.0);
    std::vector<double> upper(static_cast<std::size_t>(rows), 0.0);
    check(markov_ecdf_table(downtime.data(), years, 1.0, 0.05, 0, rows, heights.data(),
                            probability.data(), lower.data(), upper.data()) == rows,
          "the table is written");
    check_close(heights.back(), 1417.0, 1e-9, "the last row sits above the sample");
    check_close(probability.front(), 0.0, 1e-12, "no year has zero downtime");
    check_close(probability.back(), 1.0, 1e-12, "every year is below the last row");

    bool band_ok = true;
    for (int row = 0; row < rows; ++row) {
        band_ok = band_ok && lower[row] <= probability[row] + 1e-12 &&
                  probability[row] <= upper[row] + 1e-12;
        if (row > 0) {
            band_ok = band_ok && probability[row] >= probability[row - 1];
        }
    }
    check(band_ok, "the cumulative probability is monotone inside its band");
    const double dkw = std::sqrt(std::log(2.0 / 0.05) / static_cast<double>(years));
    check_close(upper.front(), dkw, 1e-9, "the band is sqrt(ln(2/alpha) / n)");

    std::vector<double> tight_lower(static_cast<std::size_t>(rows), 0.0);
    std::vector<double> tight_upper(static_cast<std::size_t>(rows), 0.0);
    markov_ecdf_table(downtime.data(), years, 1.0, 0.05, 1, rows, heights.data(),
                      probability.data(), tight_lower.data(), tight_upper.data());
    check_close(tight_upper.front(), std::sqrt(std::log(2.0 / 0.05) / (2.0 * years)), 1e-9,
                "the tight band is sqrt(ln(2/alpha) / 2n)");

    // -- the linked model: an influence period removes the wait ------------
    // A stops in February, B is unworkable in April. B starts the hour after A
    // finished - A needs 747 hours in one go, so it leaves February and March
    // behind and finishes on 1 April at 02:00 - and D(A, B), 1 416 h, covers
    // April: the linked run finishes B without an hour of waiting while the
    // independent baseline waits out the month.
    std::vector<unsigned char> pair_record(months.size() * 2, 1);
    const std::vector<unsigned char> no_february = record(months, {2});
    const std::vector<unsigned char> no_april = record(months, {4});
    for (std::size_t sample = 0; sample < months.size(); ++sample) {
        pair_record[sample] = no_february[sample];
        pair_record[months.size() + sample] = no_april[sample];
    }
    double durations[2] = {747.0, 24.0};
    int modes[2] = {0, 0};
    double suspends[2] = {0.0, 0.0};
    double resumes[2] = {0.0, 0.0};
    int links[2] = {-1, 0};

    markov_model* pair = nullptr;
    status = markov_prepare(pair_record.data(), 2, samples, months.data(), 60, durations,
                            modes, suspends, resumes, links, nullptr, &pair, nullptr);
    check(status == MARKOV_OK && pair != nullptr, "two linked operations prepare");

    const int periods = markov_influence(pair, 0, 1, nullptr, 0);
    check(periods == 1, "the record holds one influence period for the pair");
    std::vector<int> values(periods > 0 ? static_cast<std::size_t>(periods) : 0, 0);
    check(markov_influence(pair, 0, 1, values.data(), periods) == periods,
          "the influence periods come out");
    check(periods == 1 && values[0] == 1416, "D is 1 416 h: 1 February to 1 April");

    const std::size_t cells = static_cast<std::size_t>(years) * 2;
    std::vector<double> downtime_linked(cells, 0.0);
    std::vector<double> downtime_free(cells, 0.0);
    std::vector<double> total_linked(static_cast<std::size_t>(years), 0.0);
    std::vector<double> total_free(static_cast<std::size_t>(years), 0.0);
    std::vector<double> project_linked(static_cast<std::size_t>(years), 0.0);
    markov_run(pair, years, 0, 7u, 1, downtime_linked.data(), total_linked.data(),
               project_linked.data(), nullptr, nullptr, nullptr, nullptr);
    markov_run(pair, years, 0, 7u, 0, downtime_free.data(), total_free.data(),
               project_linked.data(), nullptr, nullptr, nullptr, nullptr);
    check_close(downtime_linked[0], 1416.0, 1e-9, "A waits out February and March");
    check_close(downtime_linked[1], 0.0, 1e-9, "B is workable inside D(A, B): no wait");
    // Without the link B starts on 1 April 03:00 and waits out the rest of the
    // month - 717 hours, April being 30 days long.
    check_close(downtime_free[1], 717.0, 1e-9, "without the link B waits out April");
    check(total_linked[0] < total_free[0], "the link removes waiting time");

    std::printf("\n%d linked years of 2 operations: %s\n", years,
                total_linked[0] < total_free[0] ? "linked run is shorter" : "unexpected");

    // -- figure 6.6, step 6: a period that expired before its operation -----
    // Three operations, A -> B -> D. A is workable in January only, so it has a
    // single 1 -> 0 transition, at the turn of the month, and D's first stop
    // comes 5 h later: D(A, D) = 5. B is workable all year and 100 h long, so D
    // starts on 2 January at 05:00, long after A's period ran out. D cannot
    // work in January, so it waits for 1 February - 643 h - exactly as in the
    // unlinked run: an expired period forces nothing, and the first symbol of D
    // is the cross-transition of equation 6.1 (here a 0, like pi1).
    {
        const std::size_t january = 744;
        std::vector<unsigned char> three(months.size() * 3, 1);
        for (std::size_t sample = 0; sample < months.size(); ++sample) {
            three[sample] = sample < january ? 1 : 0;
            three[months.size() + sample] = 1;
            unsigned char stopped = 1;
            if (sample < january || sample == january + 5) {
                stopped = 0;
            }
            three[2 * months.size() + sample] = stopped;
        }
        double three_durations[3] = {1.0, 100.0, 1.0};
        int three_modes[3] = {0, 0, 0};
        double three_zero[3] = {0.0, 0.0, 0.0};
        int three_links[3] = {-1, 0, 1};

        markov_model* three_model = nullptr;
        status = markov_prepare(three.data(), 3, samples, months.data(), 60, three_durations,
                                three_modes, three_zero, three_zero, three_links, nullptr,
                                &three_model, nullptr);
        check(status == MARKOV_OK && three_model != nullptr, "three operations prepare");
        const int expired = markov_influence(three_model, 0, 2, nullptr, 0);
        check(expired == 1, "the record holds one period from A to D");
        std::vector<int> expired_values(expired > 0 ? static_cast<std::size_t>(expired) : 0, 0);
        markov_influence(three_model, 0, 2, expired_values.data(), expired);
        check(expired == 1 && expired_values[0] == 5, "D(A, D) is 5 h");

        std::vector<double> three_linked(static_cast<std::size_t>(years) * 3, 0.0);
        std::vector<double> three_free(static_cast<std::size_t>(years) * 3, 0.0);
        std::vector<double> three_total(static_cast<std::size_t>(years), 0.0);
        std::vector<double> three_project(static_cast<std::size_t>(years), 0.0);
        markov_run(three_model, 1, 0, 3u, 1, three_linked.data(), three_total.data(),
                   three_project.data(), nullptr, nullptr, nullptr, nullptr);
        markov_run(three_model, 1, 0, 3u, 0, three_free.data(), three_total.data(),
                   three_project.data(), nullptr, nullptr, nullptr, nullptr);
        check_close(three_linked[0], 0.0, 1e-9, "A works at once");
        check_close(three_linked[1], 0.0, 1e-9, "B is workable throughout");
        check_close(three_linked[2], 643.0, 1e-9,
                    "D waits out January: the period of A had finished");
        check_close(three_free[2], 643.0, 1e-9, "the expired period adds nothing to D");
        check_close(three_project[0], 1.0 + 100.0 + 1.0 + 643.0, 1e-9,
                    "the project is work plus downtime");
        markov_free(three_model);
    }

    // -- equation 6.1, counted by hand -------------------------------------
    // Seven January samples, A = 1 1 1 1 0 0 0, B = 1 1 1 0 0 0 1:
    //   from a workable A, 3 of 4 stay workable  -> P(1 -> 1) = 3/4
    //   from a stopped A,  1 of 3 recovers       -> P(0 -> 1) = 1/3
    // A month without samples has no row of its own and repeats the pooled
    // record, which here is all of January.
    {
        const int short_months[7] = {1, 1, 1, 1, 1, 1, 1};
        const unsigned char short_record[14] = {1, 1, 1, 1, 0, 0, 0,
                                                1, 1, 1, 0, 0, 0, 1};
        double short_durations[2] = {1.0, 1.0};
        int short_modes[2] = {0, 0};
        double short_suspends[2] = {0.0, 0.0};
        double short_resumes[2] = {0.0, 0.0};
        int short_links[2] = {-1, 0};

        markov_model* counted = nullptr;
        status = markov_prepare(short_record, 2, 7, short_months, 60, short_durations,
                                short_modes, short_suspends, short_resumes, short_links,
                                nullptr, &counted, nullptr);
        check(status == MARKOV_OK && counted != nullptr,
              "the hand-counted record prepares");

        double table[48] = {};
        check(markov_cross(counted, 0, 1, table) == 48,
              "its cross-transition table comes out");
        check_close(table[(0 * 2 + 1) * 2 + 1], 0.75, 1e-12, "P(1 -> 1) in January is 3/4");
        check_close(table[(0 * 2 + 1) * 2 + 0], 0.25, 1e-12, "P(1 -> 0) in January is 1/4");
        check_close(table[(0 * 2 + 0) * 2 + 1], 1.0 / 3.0, 1e-12,
                    "P(0 -> 1) in January is 1/3");
        check_close(table[(0 * 2 + 0) * 2 + 0], 2.0 / 3.0, 1e-12,
                    "P(0 -> 0) in January is 2/3");
        check_close(table[(11 * 2 + 1) * 2 + 1], 0.75, 1e-12,
                    "December repeats the pooled record");
        check(markov_cross(counted, 1, 0, table) == MARKOV_ERROR_ARGUMENT,
              "a pair the sequence does not link has no cross-transition");
        markov_free(counted);
    }

    // -- section 6.4.3: the joint chain of a coupled pair, counted by hand ---
    // Eight hourly January samples, A = 1 1 1 0 0 1 1 1, B = 1 1 0 0 1 1 1 1:
    // the joint state 2a + b runs 3 3 2 0 1 3 3 3, so
    //   [1 1] -> [1 1] three times and [1 1] -> [1 0] once (3/4 and 1/4),
    //   [1 0] -> [0 0], [0 0] -> [0 1], [0 1] -> [1 1] once each (1),
    // and the pair is in [1 1] in five samples of the eight (pi = 5/8).
    {
        const int joint_months[8] = {1, 1, 1, 1, 1, 1, 1, 1};
        const unsigned char joint_record[16] = {1, 1, 1, 0, 0, 1, 1, 1,
                                                1, 1, 0, 0, 1, 1, 1, 1};
        double hand_durations[2] = {1.0, 1.0};
        int hand_modes[2] = {0, 0};
        double hand_zero[2] = {0.0, 0.0};
        int hand_links[2] = {-1, 0};
        int hand_coupled[2] = {0, 1};

        markov_model* hand = nullptr;
        status = markov_prepare(joint_record, 2, 8, joint_months, 60, hand_durations,
                                hand_modes, hand_zero, hand_zero, hand_links, hand_coupled,
                                &hand, report);
        check(status == MARKOV_OK && hand != nullptr, "a coupled pair prepares");
        check(status == MARKOV_OK && report[5] == 1, "the model holds one coupled pair");

        double joint[192] = {};
        double initial[48] = {};
        check(markov_coupled(hand, 0, 1, joint, initial) == 192,
              "the joint chain of the pair comes out");
        check_close(joint[(0 * 4 + 3) * 4 + 3], 0.75, 1e-12, "P([1 1] -> [1 1]) is 3/4");
        check_close(joint[(0 * 4 + 3) * 4 + 2], 0.25, 1e-12, "P([1 1] -> [1 0]) is 1/4");
        check_close(joint[(0 * 4 + 2) * 4 + 0], 1.0, 1e-12, "P([1 0] -> [0 0]) is 1");
        check_close(joint[(0 * 4 + 0) * 4 + 1], 1.0, 1e-12, "P([0 0] -> [0 1]) is 1");
        check_close(joint[(0 * 4 + 1) * 4 + 3], 1.0, 1e-12, "P([0 1] -> [1 1]) is 1");
        check_close(joint[(11 * 4 + 3) * 4 + 3], 0.75, 1e-12,
                    "December repeats the pooled record");
        check_close(initial[3], 5.0 / 8.0, 1e-12, "the pair is in [1 1] five samples of eight");
        check_close(initial[2], 1.0 / 8.0, 1e-12, "and in [1 0] one of eight");
        check(markov_coupled(hand, 1, 0, joint, initial) == MARKOV_ERROR_ARGUMENT,
              "a pair the sequence does not couple has no joint chain");
        markov_free(hand);
    }

    // -- the coupled pair of a full year -----------------------------------
    // A is stopped in January and workable afterwards, B all year, so the pair sits
    // in [0 1] through January and in [1 1] from February on. Started on 1 February,
    // 24 h of work each: the first operation is done on 1 February 23:00 and the
    // second one on 2 February 23:00 - 48 timesteps of project and no waiting.
    {
        std::vector<unsigned char> coupled_year(months.size() * 2, 1);
        for (std::size_t sample = 0; sample < months.size(); ++sample) {
            coupled_year[sample] = months[sample] == 1 ? 0 : 1;
        }
        double year_durations[2] = {24.0, 24.0};
        int year_modes[2] = {0, 0};
        double year_zero[2] = {0.0, 0.0};
        int year_links[2] = {-1, 0};
        int year_coupled[2] = {0, 1};

        markov_model* joined = nullptr;
        status = markov_prepare(coupled_year.data(), 2, samples, months.data(), 60,
                                year_durations, year_modes, year_zero, year_zero, year_links,
                                year_coupled, &joined, nullptr);
        check(status == MARKOV_OK && joined != nullptr, "a coupled pair of a full year prepares");

        std::vector<double> joined_downtime(2, 0.0);
        std::vector<double> joined_total(1, 0.0);
        std::vector<double> joined_project(1, 0.0);
        markov_run(joined, 1, 744, 11u, 1, joined_downtime.data(), joined_total.data(),
                   joined_project.data(), nullptr, nullptr, nullptr, nullptr);
        check_close(joined_downtime[0], 0.0, 1e-9,
                    "the pair works as soon as both operations are workable");
        check_close(joined_downtime[1], 0.0, 1e-9,
                    "the second operation carries none of the pair's wait");
        check_close(joined_project[0], 48.0, 1e-9, "48 h of work make a 48 h project");
        markov_free(joined);
    }

    // -- the couplings the joint chain cannot express ----------------------
    {
        std::vector<unsigned char> exclusive(months.size() * 2, 1);
        for (std::size_t sample = 0; sample < months.size(); ++sample) {
            const bool first_half = months[sample] <= 6;
            exclusive[sample] = first_half ? 1 : 0;
            exclusive[months.size() + sample] = first_half ? 0 : 1;
        }
        const std::vector<unsigned char> always(months.size() * 2, 1);
        double refused_durations[2] = {1.0, 1.0};
        int refused_modes[2] = {0, 0};
        double refused_zero[2] = {0.0, 0.0};
        int refused_links[2] = {-1, 0};
        int coupled_second[2] = {0, 1};
        int coupled_first[2] = {1, 1};
        int continuous_modes[2] = {1, 0};

        markov_model* refused = nullptr;
        check(markov_prepare(exclusive.data(), 2, samples, months.data(), 60,
                             refused_durations, refused_modes, refused_zero, refused_zero,
                             refused_links, coupled_second, &refused,
                             nullptr) == MARKOV_ERROR_COUPLED,
              "a pair never workable at the same timestep is refused");
        check(refused == nullptr, "a refused pair leaves no model behind");
        check(markov_prepare(always.data(), 2, samples, months.data(), 60,
                             refused_durations, refused_modes, refused_zero, refused_zero,
                             refused_links, coupled_first, &refused,
                             nullptr) == MARKOV_ERROR_ARGUMENT,
              "coupling an operation that starts the project is refused");
        check(markov_prepare(always.data(), 2, samples, months.data(), 60,
                             refused_durations, continuous_modes, refused_zero, refused_zero,
                             refused_links, coupled_second, &refused,
                             nullptr) == MARKOV_ERROR_COUPLED_CHAIN,
              "a coupled pair with an operation that runs continuously is refused");

        std::vector<unsigned char> three_ops(months.size() * 3, 1);
        double chain_durations[3] = {1.0, 1.0, 1.0};
        int chain_modes[3] = {0, 0, 0};
        double chain_zero[3] = {0.0, 0.0, 0.0};
        int chain_links[3] = {-1, 0, 1};
        int chain_coupled[3] = {0, 1, 1};
        check(markov_prepare(three_ops.data(), 3, samples, months.data(), 60, chain_durations,
                             chain_modes, chain_zero, chain_zero, chain_links, chain_coupled,
                             &refused, nullptr) == MARKOV_ERROR_COUPLED_CHAIN,
              "two couplings through one operation are refused");
    }

    // -- how long a run takes ---------------------------------------------
    // The GUI estimates the cost of another start date from this number.
    const int big_years = 200;
    std::vector<double> big_downtime(static_cast<std::size_t>(big_years) * 2, 0.0);
    std::vector<double> big_total(static_cast<std::size_t>(big_years), 0.0);
    std::vector<double> big_project(static_cast<std::size_t>(big_years), 0.0);
    int timing[8] = {};
    markov_run(pair, big_years, 0, 1u, 1, big_downtime.data(), big_total.data(),
               big_project.data(), nullptr, nullptr, nullptr, timing);
    std::printf("\n%d linked years of 2 operations: %d ms, %d timesteps\n", big_years,
                timing[0], timing[2]);

    markov_free(pair);
    markov_free(model);
    markov_free(nullptr);

    std::printf("\n%s\n", failures == 0 ? "all checks passed" : "CHECKS FAILED");
    return failures == 0 ? 0 : 1;
}

