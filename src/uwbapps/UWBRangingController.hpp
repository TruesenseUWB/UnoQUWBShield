// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl

#ifndef UWBRANGINGCONTROLLER
#define UWBRANGINGCONTROLLER


#include "UWB.hpp"
#include "UWBSession.hpp"
#include "UWBMacAddressList.hpp"

class  UWBRangingController:public UWBSession {

private:
	void setCommonParams(uint32_t session_ID, UWBMacAddress srcAddr)
	{
		sessionID(session_ID);
		sessionType(uwb::SessionType::RANGING);
		rangingParams.deviceRole(uwb::DeviceRole::INITIATOR);
		rangingParams.deviceType(uwb::DeviceType::CONTROLLER);
		rangingParams.rangingRoundUsage(uwb::RangingMethod::DS_TWR);
		rangingParams.scheduledMode(uwb::ScheduledMode::TIME_SCHEDULED);
		rangingParams.deviceMacAddr(srcAddr);

		appParams.frameConfig(uwb::RfFrameConfig::SP3);
		appParams.slotPerRR(25);		
		appParams.rangingDuration(200);
		appParams.stsConfig(uwb::StsConfig::StaticSts);
		appParams.sfdId(2);
		appParams.preambleCodeIndex(10);	
	}

public:     
	UWBRangingController(uint32_t session_ID, UWBMacAddress srcAddr, UWBMacAddress dstAddr)
	{
		setCommonParams(session_ID, srcAddr);
		rangingParams.multiNodeMode(uwb::MultiNodeMode::UNICAST);
		appParams.noOfControlees(1);
	    appParams.destinationMacAddr(dstAddr);	        
	}
	
	UWBRangingController(uint32_t session_ID, UWBMacAddress srcAddr, UWBMacAddressList dstAddr)
	{
		setCommonParams(session_ID, srcAddr);
		rangingParams.multiNodeMode(uwb::MultiNodeMode::MULTICAST);
		appParams.noOfControlees(static_cast<uint8_t>(dstAddr.size()));
	    appParams.destinationMacAddr(dstAddr);	        
	}	
};

#endif/* UWBRANGINGCONTROLLER */
