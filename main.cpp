#include "api.hpp"
#include "lan_stream.hpp"
#include "third_party/json.hpp"
#include <windows.h>
#include <AK/AkWwiseSDKVersion.h>
#include <AK/SoundEngine/Common/AkMemoryMgr.h>
#include <AK/SoundEngine/Common/AkModule.h>
#include <AK/SoundEngine/Common/AkSoundEngine.h>
#include <AK/SoundEngine/Common/IAkStreamMgr.h>
#include <AK/MusicEngine/Common/AkMusicEngine.h>
#include <AK/Plugin/AkVorbisDecoderFactory.h>
#include <AK/Tools/Common/AkMonitorError.h>
#include "AkDefaultIOHookDeferred.h"
#include "plugins.hpp"
#include <atomic>
#include <iostream>
#include <string>
#include <thread>
#include <filesystem>
#include <stdexcept>
#include <mutex>
#include <cmath>
#include <fstream>
#include <vector>
static_assert(AK_WWISESDK_VERSION_MAJOR==2023 && AK_WWISESDK_VERSION_MINOR==1 &&
              AK_WWISESDK_VERSION_SUBMINOR==3 && AK_WWISESDK_VERSION_BUILD==8471,
              "Require 2023.1.3.8471");
namespace fs=std::filesystem;
namespace SE=AK::SoundEngine;
using Json=nlohmann::json;
static std::atomic_bool quit=false;
static bool measure=false;
static bool extraMedia=false;
struct Sample { ULONGLONG ms; float rms; };
static Sample samples[32000];
static unsigned countSamples=0;
static void capture(AkAudioBuffer& b,AkOutputDeviceID,void*){
    if(countSamples>=32000)return;
    auto data=static_cast<const float*>(b.GetInterleavedData());
    unsigned n=b.uValidFrames*b.NumChannels();
    double energy=0;
    if(data)for(unsigned i=0;i<n;++i)energy+=double(data[i])*data[i];
    samples[countSamples++]={GetTickCount64(),n?float(std::sqrt(energy/n)):0.f};
}
static BOOL WINAPI interrupt(DWORD type){
    if(type==CTRL_C_EVENT || type==CTRL_BREAK_EVENT){quit=true;return TRUE;}
    return FALSE;
}
static void check(AKRESULT r,const char* step){
    if(r!=AK_Success)
        throw std::runtime_error(std::string(step)+" AKRESULT="+std::to_string(int(r)));
}
static std::string wideToUtf8(const wchar_t* ws){
    if(!ws || !ws[0])return "";
    int len=WideCharToMultiByte(CP_UTF8,0,ws,-1,nullptr,0,nullptr,nullptr);
    if(len<=1)return "";
    std::string out(len-1,'\0');
    WideCharToMultiByte(CP_UTF8,0,ws,-1,out.data(),len,nullptr,nullptr);
    return out;
}

class Engine {
    CAkDefaultIOHookDeferred io;
    bool memory=false,stream=false,device=false,sound=false,music=false;
    static constexpr AkGameObjectID emitter=1;
    std::mutex commands;
    lan::LanFlacServer lanServer;
    std::string currentOutputKey="default";
    AkOutputDeviceID lanOutputId=AK_INVALID_OUTPUT_DEVICE_ID;
    bool captureRegistered=false;
    float currentGain=1.0f;

    static void onLanCapture(AkAudioBuffer& b,AkOutputDeviceID,void* cookie){
        auto* self=static_cast<Engine*>(cookie);
        if(!self)return;
        auto* data=static_cast<const float*>(b.GetInterleavedData());
        if(data && b.uValidFrames>0)
            self->lanServer.pushInterleavedFloat(data,b.uValidFrames,b.NumChannels());
    }
    void unregisterLanCapture(){
        if(captureRegistered){
            SE::UnregisterCaptureCallback(onLanCapture,lanOutputId,this);
            captureRegistered=false;
            lanOutputId=AK_INVALID_OUTPUT_DEVICE_ID;
        }
    }
    Json lanStatusJson(){
        auto st=lanServer.status();
        return {{"active",st.active},{"ip",st.ip},{"port",st.port},{"url",st.url},{"frames",st.frames}};
    }
public:
    void start(fs::path assets){
        if(skippedPlugins[0]) std::cerr<<"Optional plugins skipped:"<<skippedPlugins<<'\n';
        auto high=assets/L"audiohigh", shared=assets/L"audio";
        if(!fs::is_directory(high/L"Media") || !fs::is_directory(shared/L"Media"))
            throw std::runtime_error("Expected audiohigh/Media and audio/Media under assets");
        AkMemSettings mem{};
        AK::MemoryMgr::GetDefaultSettings(mem);
        check(AK::MemoryMgr::Init(&mem),"MemoryMgr"); memory=true;
        AkStreamMgrSettings sm{};
        AK::StreamMgr::GetDefaultSettings(sm);
        if(!AK::StreamMgr::Create(sm)) throw std::runtime_error("StreamMgr");
        stream=true;
        AkDeviceSettings ds{};
        AK::StreamMgr::GetDefaultDeviceSettings(ds);
        check(io.Init(ds),"IO init");device=true;
        for(auto path:{shared,shared/L"Media",high,high/L"Media"}){
            auto base=path.wstring()+L"\\";
            check(io.AddBasePath(base.c_str()),"AddBasePath");
        }
        AkInitSettings cfg{};
        AkPlatformInitSettings platform{};
        SE::GetDefaultInitSettings(cfg);
        SE::GetDefaultPlatformInitSettings(platform);
        check(SE::Init(&cfg,&platform),"SoundEngine");sound=true;
        AkMusicSettings mc{};
        AK::MusicEngine::GetDefaultInitSettings(mc);
        check(AK::MusicEngine::Init(&mc),"MusicEngine");music=true;
        check(SE::RegisterGameObj(emitter,"Music"),"RegisterGameObj");
        check(SE::SetDefaultListeners(&emitter,1),"SetDefaultListeners");
        AK::Monitor::SetLocalOutput(AK::Monitor::ErrorLevel_All,
            [](AK::Monitor::ErrorCode code,const AkOSChar* msg,AK::Monitor::ErrorLevel,AkPlayingID,AkGameObjectID){
                std::wcerr<<L"Wwise ["<<code<<L"] "<<msg<<L"\n";
            });
        for(auto name:{"Init.bnk","card_streaming_00.bnk","card_structures_00.bnk","card_events_00.bnk"}){
            AkBankID bank{};
            AKRESULT r=SE::LoadBank(name,bank);
            std::cerr<<name<<" bank="<<bank<<" result="<<r<<'\n';
            if(r!=AK_Success) std::cerr<<"Check IO paths, plugin registration and SDK version. Required bank cannot be skipped.\n";
            check(r,name);
        }
        if(extraMedia){
            for(auto name:{"card_media_00.bnk","card_media_utility.bnk"}){
                AkBankID bank{};
                auto r=SE::LoadBank(name,bank);
                std::cerr<<name<<" optional media result="<<r<<'\n';
            }
        }
        if(measure)check(SE::RegisterCaptureCallback(capture),"RegisterCaptureCallback");
    }
    Result apply(Command c){
        std::lock_guard<std::mutex> guard(commands);
        AKRESULT r=AK_Fail;
        AkPlayingID playing=AK_INVALID_PLAYING_ID;
        switch(c.op){
        case Op::Event:
            playing=SE::PostEvent(c.id,emitter);
            r=playing!=AK_INVALID_PLAYING_ID?AK_Success:AK_Fail;
            break;
        case Op::State:r=SE::SetState(c.id,c.state);break;
        case Op::Switch:r=SE::SetSwitch(c.id,c.state,emitter);break;
        case Op::Rtpc:r=SE::SetRTPCValue(c.id,c.value,AK_INVALID_GAME_OBJECT,350);break;
        case Op::Stop:SE::StopAll();r=AK_Success;break;
        case Op::Gain:
            currentGain=std::max(0.0f,std::min(2.0f,c.value));
            r=SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
            break;
        }
        std::cerr<<"ms="<<GetTickCount64()<<" op="<<int(c.op)<<" id="<<c.id<<" state="<<c.state<<" value="<<c.value
                 <<" AKRESULT="<<r<<" playing="<<playing<<'\n';
        if(measure && c.op==Op::Stop)quit=true;
        return {r==AK_Success,uint32_t(r),playing};
    }
    std::string getDevicesJson(){
        std::lock_guard<std::mutex> guard(commands);
        Json list=Json::array();
        list.push_back({{"id","default"},{"mode","default"},{"device_id",0},{"is_default",true}});
        list.push_back({{"id","lan"},{"mode","lan"},{"device_id",0},{"is_default",false}});
        AkUniqueID sysId=SE::GetIDFromString("System");
        AkUInt32 count=0;
        if(SE::GetDeviceList(sysId,count,nullptr)==AK_Success && count>0){
            std::vector<AkDeviceDescription> devs(count);
            if(SE::GetDeviceList(sysId,count,devs.data())==AK_Success){
                for(AkUInt32 i=0;i<count;++i){
                    if(devs[i].deviceStateMask==AkDeviceState_Active){
                        list.push_back({
                            {"id","sys:"+std::to_string(devs[i].idDevice)},
                            {"mode","system"},
                            {"device_id",devs[i].idDevice},
                            {"name",wideToUtf8(devs[i].deviceName)},
                            {"is_default",devs[i].isDefaultDevice}
                        });
                    }
                }
            }
        }
        return Json({{"ok",true},{"current",currentOutputKey},{"devices",list},{"lan",lanStatusJson()}}).dump();
    }
    std::string setOutputJson(const std::string& body){
        std::lock_guard<std::mutex> guard(commands);
        std::string mode;
        uint32_t devId=0;
        try {
            auto j=Json::parse(body);
            mode=j.at("mode").get<std::string>();
            if(j.contains("device_id")) devId=j.at("device_id").get<uint32_t>();
        } catch(const std::exception&){
            return Json({{"ok",false},{"error","invalid output request"}}).dump();
        }
        unregisterLanCapture();
        if(mode=="lan"){
            auto st=lanServer.start(8766);
            if(!st.active)
                return Json({{"ok",false},{"error","failed to bind LAN stream port"}}).dump();
            AkOutputSettings s("No_Output",0,AkChannelConfig(2,AK_SPEAKER_SETUP_STEREO));
            AkOutputDeviceID outId=AK_INVALID_OUTPUT_DEVICE_ID;
            AKRESULT r=SE::ReplaceOutput(s,0,&outId);
            if(r!=AK_Success){
                lanServer.stop();
                return Json({{"ok",false},{"error","ReplaceOutput(No_Output) failed"},{"result",uint32_t(r)}}).dump();
            }
            if(outId==0 || outId==AK_INVALID_OUTPUT_DEVICE_ID)
                outId=SE::GetOutputID("No_Output",0);
            AKRESULT cr=AK_Fail;
            for(int attempt=0;attempt<25;++attempt){
                cr=SE::RegisterCaptureCallback(onLanCapture,outId,this);
                if(cr==AK_Success)break;
                std::this_thread::sleep_for(std::chrono::milliseconds(20));
            }
            if(cr!=AK_Success){
                lanServer.stop();
                SE::ReplaceOutput(AkOutputSettings("System",0),0);
                return Json({{"ok",false},{"error","RegisterCaptureCallback failed"},{"result",uint32_t(cr)}}).dump();
            }
            lanOutputId=outId;
            captureRegistered=true;
            currentOutputKey="lan";
            SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
            return Json({{"ok",true},{"current",currentOutputKey},{"lan",lanStatusJson()}}).dump();
        }
        lanServer.stop();
        AkUInt32 targetId=(mode=="system")?devId:0;
        AkOutputSettings s("System",targetId);
        AKRESULT r=SE::ReplaceOutput(s,0);
        if(r!=AK_Success)
            return Json({{"ok",false},{"error","ReplaceOutput(System) failed"},{"result",uint32_t(r)}}).dump();
        currentOutputKey=(mode=="system")?("sys:"+std::to_string(devId)):"default";
        SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
        return Json({{"ok",true},{"current",currentOutputKey},{"lan",lanStatusJson()}}).dump();
    }
    ~Engine(){
        unregisterLanCapture();
        lanServer.stop();
        if(sound){ SE::StopAll();SE::RenderAudio();SE::ClearBanks();SE::UnregisterAllGameObj(); }
        if(music) AK::MusicEngine::Term();
        if(sound) SE::Term();
        if(measure){
            std::ofstream out("levels.csv");
            out<<"ms,rms\n";
            for(unsigned i=0;i<countSamples;++i)out<<samples[i].ms<<','<<samples[i].rms<<'\n';
        }
        if(device) io.Term();
        if(stream) AK::IAkStreamMgr::Get()->Destroy();
        if(memory) AK::MemoryMgr::Term();
    }
};
int wmain(int argc,wchar_t** argv){
    try {
        SetConsoleCtrlHandler(interrupt,TRUE);
        measure=argc>2 && std::wstring(argv[2])==L"--measure";
        extraMedia=argc>2 && std::wstring(argv[2])==L"--desktop";
        if(extraMedia){
            std::thread([]{
                std::string line;
                std::getline(std::cin,line);
                quit=true;
            }).detach();
        }
        Engine engine;
        engine.start(fs::absolute(argc>1?argv[1]:L"assets"));
        std::thread audio([]{
            while(!quit){
                auto next=std::chrono::steady_clock::now()+std::chrono::milliseconds(20);
                if(SE::RenderAudio()!=AK_Success){std::cerr<<"RenderAudio failed\n";quit=true;}
                std::this_thread::sleep_until(next);
            }
        });
        bool ok=false;
        try {
            ExtraHandlers extra{
                [&]{return engine.getDevicesJson();},
                [&](const std::string& body){return engine.setOutputJson(body);}
            };
            ok=serve([&](Command c){return engine.apply(c);},[]{return quit.load();},extra);
        } catch(...){quit=true;audio.join();throw;}
        quit=true;audio.join();
        return ok?0:1;
    } catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
