#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

struct Trip {
    double lat1, lon1, lat2, lon2, miles;
    std::int32_t hour, seconds;
};
static_assert(sizeof(Trip) == 48);
struct Bucket {
    std::int64_t trips{}, metered{}, direct{}, seconds{};
    Bucket& operator+=(const Bucket& x) {
        trips += x.trips; metered += x.metered; direct += x.direct; seconds += x.seconds;
        return *this;
    }
};
using Table = std::array<Bucket, 24>;
inline Bucket measure(const Trip& t) {
    constexpr double rad = 0.017453292519943295;
    double a = std::sin((t.lat2 - t.lat1) * rad / 2);
    double b = std::sin((t.lon2 - t.lon1) * rad / 2);
    double h = a*a + std::cos(t.lat1*rad) * std::cos(t.lat2*rad) * b*b;
    double direct = 12742000.0 * std::asin(std::sqrt(std::clamp(h, 0.0, 1.0)));
    return {1, std::llround(t.miles * 1609.344), std::llround(direct), t.seconds};
}
