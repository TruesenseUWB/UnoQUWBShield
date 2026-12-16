// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl

#ifndef UWBRANGINGONETOMANY
#define UWBRANGINGONETOMANY

#include "UWBRangingController.hpp"

/**
 * @brief One-to-Many ranging Controller helper
 *
 * Initializes UWBRangingController with a list of destination addresses.
 */
class UWBRangingOneToMany : public UWBRangingController {

public:
    UWBRangingOneToMany(uint32_t session_ID, UWBMacAddress srcAddr, UWBMacAddressList dstAddr)
        : UWBRangingController(session_ID, srcAddr, dstAddr)
    {
    }
};

#endif /* UWBRANGINGONETOMANY */
