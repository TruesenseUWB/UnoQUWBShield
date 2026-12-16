// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl

#include "UWBRangingData.hpp"
#include <cstring>

// Default constructor
UWBRangingData::UWBRangingData() : result{} {
    // Initialize ranging result
    result.rcr_indication = 0;
    result.ranging_measure_type = (uint8_t) uwb::MeasurementType::ONE_WAY;
    result.mac_addr_mode_indicator = (uint8_t) uwb::MacAddressMode::SHORT;
    result.no_of_measurements = 0;
    result.sequence_number = 0;
    result.session_handle = 0;
    result.range_interval_ms = 0;

    // Initialize all measurement types in union
    memset(&result.measurements, 0, sizeof(uwb::RangingMeasurements));
   
}

// Constructor from RangingResult
UWBRangingData::UWBRangingData(const uwb::RangingResult& input_result)  {
    // Copy measurements based on measurement type
    result = input_result;
    //result.measurements = input_result.measurements;
}

UWBRangingData::UWBRangingData(const void* notification) : UWBRangingData() {
    struct TdoaNotification {
        uint64_t tag_id;
        uint64_t reference_id;
        uint64_t rx_timestamp;
        uint32_t frame_number;
        uint32_t sequence_number;
        uint32_t sync_age_ms;
        bool trusted;
        bool nlos;
    };
    static_assert(sizeof(TdoaNotification) == 40, "Unexpected notification layout");
    TdoaNotification normalized{};
    std::memcpy(&normalized, notification, sizeof(normalized));
    result.sequence_number = normalized.sequence_number;
    result.no_of_measurements = 1;
    uwb::tdoa_mesr measure{};
    measure.frame_number = normalized.frame_number;
    measure.ul_tdoa_device_id = normalized.tag_id;
    measure.rx_timestamp = normalized.rx_timestamp;
    measure.nlos = normalized.nlos;
    result.measurements.tdoa[0] = measure;
    clock = {normalized.reference_id, normalized.sync_age_ms, normalized.trusted, true};
}

uint8_t UWBRangingData::rcrIndication() const {
    return result.rcr_indication;
}

uint8_t UWBRangingData::measureType() const {
    return result.ranging_measure_type;
}

uint8_t UWBRangingData::macMode() const {
    return result.mac_addr_mode_indicator;
}

uint8_t UWBRangingData::available() const {
    if (result.ranging_measure_type == (uint8_t) uwb::MeasurementType::TWO_WAY &&
        result.no_of_measurements > uwb::MAX_RESPONDERS) {
        return uwb::MAX_RESPONDERS;
    }
    if ((result.ranging_measure_type == (uint8_t) uwb::MeasurementType::ONE_WAY ||
         result.ranging_measure_type == (uint8_t) uwb::MeasurementType::DL_TDOA) &&
        result.no_of_measurements > uwb::MAX_TDOA_MEASURES) {
        return uwb::MAX_TDOA_MEASURES;
    }
    return result.no_of_measurements;
}

uint32_t UWBRangingData::seqCtr() const {
    return result.sequence_number;
}

uint32_t UWBRangingData::sessionHandle() const {
    return result.session_handle;
}

uint32_t UWBRangingData::currRangeInterval() const {
    return result.range_interval_ms;
}

const RangingMeasures UWBRangingData::twoWayRangingMeasure() const {
    return (const RangingMeasures) result.measurements.twr;
}

const RangingMesrTdoas UWBRangingData::tdoaMeasure() const {
    return (const RangingMesrTdoas) result.measurements.tdoa;
}
const RangingMesrDlTdoas UWBRangingData::dlTdoaMeasure() const {
    return result.measurements.dltdoa;
}




