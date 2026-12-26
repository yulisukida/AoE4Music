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
#include "hifi.hpp"
#include "mix_recorder.hpp"
#include <array>
#include <atomic>
#include <cstdlib>
#include <cstdio>
#include <list>
#include <iostream>
#include <sstream>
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
    std::string out(len,'\0');
    WideCharToMultiByte(CP_UTF8,0,ws,-1,out.data(),len,nullptr,nullptr);
    out.pop_back();
    return out;
}

// Wwise may report errors while rendering. Keep console/file I/O and UTF-8
// conversion off that thread. Counters remain accurate even if the queue fills.
struct Diagnostics {
    struct Record {
        FILETIME utc;
        ULONGLONG ms;
        AK::Monitor::ErrorCode code;
        AkPlayingID playing,main;
        AkGameObjectID object;
        wchar_t text[512];
    };
    std::array<Record,128> records{};
    size_t first=0,count=0;
    std::mutex guard;
    std::atomic_uint voice{0},source{0},dropped{0};
    std::atomic<AkPlayingID> active{AK_INVALID_PLAYING_ID};

    void push(AK::Monitor::ErrorCode code,const AkOSChar* msg,AkPlayingID id,AkGameObjectID object){
        if(code==AK::Monitor::ErrorCode_VoiceStarving)++voice;
        if(code==AK::Monitor::ErrorCode_StreamingSourceStarving)++source;
        std::unique_lock<std::mutex> lock(guard,std::try_to_lock);
        if(!lock || count==records.size()){++dropped;return;}
        auto& rec=records[(first+count++)%records.size()];
        GetSystemTimeAsFileTime(&rec.utc);
        rec.ms=GetTickCount64();
        rec.code=code;
        rec.playing=id;
        rec.main=active.load();
        rec.object=object;
        wcsncpy_s(rec.text,msg?msg:L"",_TRUNCATE);
    }
    void drain(){
        for(size_t i=0;i<records.size();++i){
            Record rec;
            {
                std::lock_guard<std::mutex> lock(guard);
                if(!count)break;
                rec=records[first];
                first=(first+1)%records.size();
                --count;
            }
            SYSTEMTIME utc{},local{};
            FileTimeToSystemTime(&rec.utc,&utc);
            SystemTimeToTzSpecificLocalTime(nullptr,&utc,&local);
            char stamp[40];
            std::snprintf(stamp,sizeof stamp,"%04d-%02d-%02d %02d:%02d:%02d.%03d",
                local.wYear,local.wMonth,local.wDay,local.wHour,local.wMinute,local.wSecond,local.wMilliseconds);
            std::ostringstream line;
            line<<stamp<<" ms="<<rec.ms<<" Wwise ["<<rec.code<<"] "<<wideToUtf8(rec.text)
                <<" playing="<<rec.playing<<" main="<<rec.main<<" object="<<rec.object<<'\n';
            std::cerr<<line.str();
        }
    }
};
static Diagnostics diagnostics;

class Engine {
    CAkDefaultIOHookDeferred io;
    bool memory=false,stream=false,device=false,sound=false,music=false;
    static constexpr AkGameObjectID emitter=1;
    std::mutex commands;
    lan::LanFlacServer lanServer;
    std::string currentOutputKey="default";
    hifi::Exclusive exclusive;
    MixRecorder recorder;
    AkOutputDeviceID captureId=AK_INVALID_OUTPUT_DEVICE_ID;
    uint32_t hardwareId=0;
    Json sharedFormat;
    std::atomic<float> peak{0};
    std::atomic_uint64_t clips{0},captured{0};
    std::atomic<ULONGLONG> lastBufferMs{0};
    std::atomic<uint64_t> lastCaptureUs{0},maxGapUs{0};
    std::atomic_bool mmcss{false};
    bool exclusiveSelected=false;
    std::string fallback;
    bool captureRegistered=false;
    float currentGain=1.0f;
    AkAudioSettings audioSettings{};
    AkUInt16 refills=0;

    // A distinct cookie for each main event keeps late callbacks from a previous
    // civilization isolated. Only the command thread allocates/reclaims cookies.
    struct Music {
        AkPlayingID id=AK_INVALID_PLAYING_ID;
        AkUniqueID event=0;
        bool paused=false,fading=false;
        std::atomic_bool ended{false};
        std::atomic_uint bars{0},entries{0},exits{0},transitions{0},streamSkips{0};
    };
    std::list<Music> plays;
    Music* current=nullptr;
    static void musicCallback(AkCallbackType type,AkCallbackInfo* info){
        auto& m=*static_cast<Music*>(info->pCookie);
        switch(type){
        case AK_MusicSyncBar:++m.bars;break;
        case AK_MusicSyncEntry:++m.entries;break;
        case AK_MusicSyncExit:++m.exits;break;
        case AK_MusicSyncPoint:++m.transitions;break;
        case AK_Starvation:++m.streamSkips;break;
        case AK_EndOfEvent:{
            auto id=static_cast<AkEventCallbackInfo*>(info)->playingID;
            diagnostics.active.compare_exchange_strong(id,AK_INVALID_PLAYING_ID);
            m.ended=true; // last access by Wwise
            break;
        }
        default:break;
        }
    }
    void collectEnded(){
        plays.remove_if([&](const Music& m){
            if(!m.ended.load())return false;
            if(current==&m){current=nullptr;diagnostics.active=AK_INVALID_PLAYING_ID;}
            return true;
        });
    }
    AkPlayingID startMain(AkUniqueID event){
        auto& m=plays.emplace_back();
        m.event=event;
        constexpr AkUInt32 flags=AK_MusicSyncBar|AK_MusicSyncEntry|AK_MusicSyncExit|
            AK_MusicSyncPoint|AK_EndOfEvent|AK_Starvation|AK_EnableGetMusicPlayPosition|
            AK_EnableGetSourceStreamBuffering;
        m.id=SE::PostEvent(event,emitter,flags,musicCallback,&m);
        if(m.id==AK_INVALID_PLAYING_ID){plays.pop_back();return AK_INVALID_PLAYING_ID;}
        if(current && !current->ended && !current->fading)
            SE::ExecuteActionOnPlayingID(SE::AkActionOnEventType_Stop,current->id,current->paused?0:80);
        current=&m;
        lastBufferMs=GetTickCount64();
        diagnostics.active=m.id;
        return m.id;
    }
    AKRESULT transport(const Command& c){
        if(!current || current->ended)
            return c.op==Op::Fade?AK_Success:AK_PlayingIDNotFound;
        auto& m=*current;
        if(m.fading)return c.op==Op::Fade?AK_Success:AK_Busy;
        if(c.op==Op::Fade){
            SE::ExecuteActionOnPlayingID(SE::AkActionOnEventType_Stop,m.id,m.paused?0:c.durationMs);
            m.fading=true;
            m.paused=false;
        } else {
            bool pause=c.op==Op::Pause;
            if(m.paused==pause)return AK_Success; // Wwise pause requests can nest
            SE::ExecuteActionOnPlayingID(pause?SE::AkActionOnEventType_Pause:SE::AkActionOnEventType_Resume,
                                         m.id,80);
            m.paused=pause;
            if(!pause)lastBufferMs=GetTickCount64();
        }
        return AK_Success;
    }

    static void onCapture(AkAudioBuffer& b,AkOutputDeviceID,void* cookie){
        auto* self=static_cast<Engine*>(cookie);
        if(!self)return;
        auto* data=static_cast<const float*>(b.GetInterleavedData());
        if(!data || !b.uValidFrames)return;
        // The capture runs on Wwise's own lower-engine thread. Register once
        // on that thread, never promote the UI or the HTTP worker pool.
        struct AudioTask {
            DWORD index=0;
            HANDLE handle=AvSetMmThreadCharacteristicsW(L"Audio",&index);
            ~AudioTask(){if(handle)AvRevertMmThreadCharacteristics(handle);}
        };
        static thread_local AudioTask task;
        self->mmcss.store(task.handle!=nullptr,std::memory_order_relaxed);
        const auto now=std::chrono::steady_clock::now().time_since_epoch();
        uint64_t us=std::chrono::duration_cast<std::chrono::microseconds>(now).count();
        auto previous=self->lastCaptureUs.exchange(us,std::memory_order_relaxed);
        if(previous && us>previous && us-previous>self->maxGapUs.load())
            self->maxGapUs.store(us-previous);
        const unsigned frames=b.uValidFrames, channels=b.NumChannels();
        float maximum=0;
        unsigned clipped=0;
        for(unsigned i=0;i<frames*channels;++i){
            const float x=std::abs(data[i]);
            maximum=std::max(maximum,x);
            if(x>1.f)++clipped;
        }
        if(clipped)self->clips.fetch_add(clipped,std::memory_order_relaxed);
        self->peak.store(std::max(maximum,self->peak.load()*.93f));
        self->captured.fetch_add(frames,std::memory_order_relaxed);
        self->lastBufferMs.store(GetTickCount64());
        if(self->recorder.active())self->recorder.push(data,frames,channels);
        if(self->exclusive.active())self->exclusive.push(data,frames,channels);
        self->lanServer.pushInterleavedFloat(data,frames,channels);
    }
    void unregisterCapture(){
        if(captureRegistered){
            SE::UnregisterCaptureCallback(onCapture,captureId,this);
            captureRegistered=false;
            captureId=AK_INVALID_OUTPUT_DEVICE_ID;
        }
    }
    bool attachCapture(AkOutputDeviceID id){
        // ReplaceOutput queues the change. Wait for Wwise to activate the
        // requested sink before attaching the callback to its actual ID.
        for(int i=0;i<10 && !quit;++i){
            if(SE::RegisterCaptureCallback(onCapture,id,this)==AK_Success){
                captureId=id;captureRegistered=true;
                lastCaptureUs=0;maxGapUs=0;
                peak=0;lastBufferMs=GetTickCount64();
                return true;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(30));
        }
        return false;
    }
    void releaseOutput(){
        unregisterCapture();
        exclusive.stop();
        exclusiveSelected=false;
        lanServer.stop();
    }
    bool sharedOutput(uint32_t target){
        AkOutputDeviceID id=0;
        AKRESULT r=SE::ReplaceOutput(AkOutputSettings("System",target),0,&id);
        if(r!=AK_Success && target)return sharedOutput(0);
        if(r!=AK_Success)return false;
        hardwareId=target;
        sharedFormat=hifi::sharedFormat(target);
        currentOutputKey=target?"sys:"+std::to_string(target):"default";
        SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        if(!attachCapture(id))std::cerr<<"Shared output capture unavailable id="<<id<<"\n";
        return true;
    }
    void restoreOutput(const std::string& reason){
        releaseOutput();
        fallback=reason;
        if(!sharedOutput(hardwareId))fallback+=" / shared output unavailable";
        std::cerr<<"ms="<<GetTickCount64()<<" output fallback="<<fallback<<"\n";
    }
    Json lanStatusJson(){
        auto st=lanServer.status();
        return {{"active",st.active},{"ip",st.ip},{"port",st.port},{"url",st.url},{"frames",st.frames},
                {"dropped_blocks",st.droppedBlocks}};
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
        // On Windows this SDK defaults to 512. A music player can tolerate
        // some extra latency for a longer output safety margin.
        cfg.uNumSamplesPerFrame=1024;
        if(const char* n=std::getenv("IMPERIAL_OPUS_FRAME"); n && std::string(n)=="512")
            cfg.uNumSamplesPerFrame=512;
        // Music playback can trade a little control latency for more protection
        // against scheduling spikes. Allow A/B tests without a rebuild.
        platform.uNumRefillsInVoice=6;
        if(const char* n=std::getenv("IMPERIAL_OPUS_REFILLS"); n && n[0]>='4' && n[0]<='8' && !n[1])
            platform.uNumRefillsInVoice=static_cast<AkUInt16>(n[0]-'0');
        refills=platform.uNumRefillsInVoice;
        check(SE::Init(&cfg,&platform),"SoundEngine");sound=true;
        AkMusicSettings mc{};
        AK::MusicEngine::GetDefaultInitSettings(mc);
        check(AK::MusicEngine::Init(&mc),"MusicEngine");music=true;
        check(SE::GetAudioSettings(audioSettings),"GetAudioSettings");
        std::cerr<<"ms="<<GetTickCount64()<<" audio sample_rate="<<audioSettings.uNumSamplesPerSecond
                 <<" frame_samples="<<audioSettings.uNumSamplesPerFrame<<" refills="<<refills
                 <<" audio_thread="<<cfg.bUseLEngineThread<<" io_bytes="<<ds.uIOMemorySize
                 <<" stream_target_ms="<<ds.fTargetAutoStmBufferLength<<'\n';
        check(SE::RegisterGameObj(emitter,"Music"),"RegisterGameObj");
        check(SE::SetDefaultListeners(&emitter,1),"SetDefaultListeners");
        AK::Monitor::SetLocalOutput(AK::Monitor::ErrorLevel_All,
            [](AK::Monitor::ErrorCode code,const AkOSChar* msg,AK::Monitor::ErrorLevel,AkPlayingID id,AkGameObjectID object){
                diagnostics.push(code,msg,id,object);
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
                if(!fs::is_regular_file(high/name) && !fs::is_regular_file(shared/name) &&
                   !fs::is_regular_file(high/L"Media"/name) && !fs::is_regular_file(shared/L"Media"/name)){
                    std::cerr<<"Optional media absent, skipping "<<name<<'\n';
                    continue;
                }
                AkBankID bank{};
                auto r=SE::LoadBank(name,bank);
                std::cerr<<name<<" optional media result="<<r<<'\n';
            }
        }
        diagnostics.drain();
        if(measure)check(SE::RegisterCaptureCallback(capture),"RegisterCaptureCallback");
    }
    Result apply(Command c){
        std::lock_guard<std::mutex> guard(commands);
        collectEnded();
        AKRESULT r=AK_Fail;
        AkPlayingID playing=AK_INVALID_PLAYING_ID;
        switch(c.op){
        case Op::Event:
            playing=c.main?startMain(c.id):SE::PostEvent(c.id,emitter);
            r=playing!=AK_INVALID_PLAYING_ID?AK_Success:AK_Fail;
            break;
        case Op::State:r=SE::SetState(c.id,c.state);break;
        case Op::Switch:r=SE::SetSwitch(c.id,c.state,emitter);break;
        case Op::Rtpc:{
            // Playlist and civilization are discrete switches, not fades.
            static const auto list=SE::GetIDFromString("mus_playlist_select");
            static const auto civ=SE::GetIDFromString("civ_local_player");
            r=SE::SetRTPCValue(c.id,c.value,AK_INVALID_GAME_OBJECT,c.id==list || c.id==civ ? 0 : 350);
            break;
        }
        case Op::Stop:
            SE::StopAll();
            exclusive.flush();
            current=nullptr;
            diagnostics.active=AK_INVALID_PLAYING_ID;
            r=AK_Success;
            break;
        case Op::Pause:case Op::Resume:case Op::Fade:
            r=transport(c);break;
        case Op::Gain:
            currentGain=std::max(0.0f,std::min(exclusiveSelected?1.f:2.f,c.value));
            r=SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
            break;
        }
        std::ostringstream line;
        line<<"ms="<<GetTickCount64()<<" op="<<int(c.op)<<" id="<<c.id<<" state="<<c.state<<" value="<<c.value
            <<" AKRESULT="<<r<<" playing="<<playing<<" main="<<diagnostics.active.load()<<'\n';
        std::cerr<<line.str();
        if(measure && c.op==Op::Stop)quit=true;
        return {r==AK_Success,uint32_t(r),playing};
    }
    std::string getStatusJson(){
        std::lock_guard<std::mutex> guard(commands);
        collectEnded();
        if(exclusiveSelected && exclusive.failed()){
            hardwareId=0; // A disconnected endpoint may still have a cached Wwise ID.
            restoreOutput("WASAPI disconnected");
        } else if(exclusiveSelected && current && !current->paused && GetTickCount64()-lastBufferMs.load()>4000)
            restoreOutput("No capture data");
        AkSegmentInfo seg{};
        AkTimeMs buffered=0;
        bool buffering=false;
        // Read Wwise's last rendered frame without extrapolation, including
        // while paused. These times describe one segment, not the whole event.
        bool valid=current && AK::MusicEngine::GetPlayingSegmentInfo(current->id,seg,false)==AK_Success
                   && seg.iActiveDuration>0;
        bool streamValid=valid && !current->paused && !current->fading &&
            SE::GetSourceStreamBuffering(current->id,buffered,buffering)==AK_Success;
        auto* m=current && !current->ended ? current : nullptr;
        valid=valid && m;
        streamValid=streamValid && m;
        return Json({
            {"ok",true},{"playing_id",m?m->id:0},{"event_id",m?m->event:0},
            {"paused",m && m->paused},{"fading",m && m->fading},
            {"bars",m?m->bars.load():0},{"entries",m?m->entries.load():0},
            {"exits",m?m->exits.load():0},{"transitions",m?m->transitions.load():0},
            {"segment_valid",valid},{"position_ms",valid?seg.iCurrentPosition:0},
            {"duration_ms",valid?seg.iActiveDuration:0},{"bar_ms",valid?std::lround(seg.fBarDuration*1000):0},
            {"stream_buffer_ms",streamValid?buffered:-1},{"buffering",streamValid && buffering},
            {"stream_skips",m?m->streamSkips.load():0},{"voice_starvations",diagnostics.voice.load()},
            {"source_starvations",diagnostics.source.load()},{"dropped_logs",diagnostics.dropped.load()},
            {"sample_rate",audioSettings.uNumSamplesPerSecond},{"frame_samples",audioSettings.uNumSamplesPerFrame},
            {"refills",refills},{"output",currentOutputKey},{"hifi",exclusive.status()},{"fallback",fallback},
            {"shared",sharedFormat},
            {"recording",recorder.status()},{"captured_frames",captured.load()},
            {"audio_mmcss",mmcss.load()},{"max_callback_gap_ms",maxGapUs.load()*.001},
            {"peak",peak.load()},{"clipped_samples",clips.load()},{"capture_ready",captureRegistered}
        }).dump();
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
        return Json({{"ok",true},{"current",currentOutputKey},{"devices",list},{"lan",lanStatusJson()},
                     {"hifi",exclusive.status()},{"fallback",fallback}}).dump();
    }
    void monitorOutput(){
        // With these authored banks the initial, implicit sink can accept a
        // capture callback without ever supplying samples. Resolve System
        // explicitly after Init.bnk and before the first playback command.
        if(!sharedOutput(0))std::cerr<<"Initial System binding failed\n";
        std::cerr<<"Initial capture="<<captureRegistered<<" output="<<captureId<<'\n';
    }
    std::string record(bool begin){
        std::lock_guard<std::mutex> guard(commands);
        bool ok=true;
        if(begin)ok=captureRegistered && (recorder.active() || recorder.start());
        else recorder.stop();
        auto out=recorder.status();
        out["ok"]=ok;
        if(!captureRegistered && begin)out["error"]="No audio capture on this device";
        return out.dump();
    }
    std::string setOutputJson(const std::string& body){
        std::lock_guard<std::mutex> guard(commands);
        std::string mode;
        uint32_t devId=0;
        try {
            auto j=Json::parse(body);
            mode=j.at("mode").get<std::string>();
            if(mode!="lan" && mode!="default" && mode!="system" && mode!="hifi")
                throw std::invalid_argument("mode");
            if(j.contains("device_id")){
                auto& v=j.at("device_id");
                if(!v.is_number_unsigned() || v.get<uint64_t>()>UINT32_MAX)
                    throw std::invalid_argument("device_id");
                devId=v.get<uint32_t>();
            }
        } catch(const std::exception&){
            return Json({{"ok",false},{"error","invalid output request"}}).dump();
        }
        if(recorder.active())return Json({{"ok",false},{"error","Stop recording first"}}).dump();
        auto response=[&](bool ok,const std::string& error=""){
            return Json({{"ok",ok},{"current",currentOutputKey},{"lan",lanStatusJson()},
                         {"hifi",exclusive.status()},{"fallback",fallback},{"error",error}}).dump();
        };
        fallback.clear();
        releaseOutput();
        if(mode=="default" || mode=="system"){
            if(!sharedOutput(mode=="default"?0:devId))return response(false,"System output failed");
            return response(true);
        }
        auto fail=[&](const std::string& reason){
            restoreOutput(reason);
            return response(false,reason);
        };
        AkOutputSettings sink("No_Output",0,AkChannelConfig(2,AK_SPEAKER_SETUP_STEREO));
        AkOutputDeviceID id=0;
        if(SE::ReplaceOutput(sink,0,&id)!=AK_Success)return fail("No_Output unavailable");
        std::this_thread::sleep_for(std::chrono::milliseconds(60));
        if(!attachCapture(id))return fail("No_Output capture unavailable");
        if(mode=="lan"){
            if(!lanServer.start(8766).active)return fail("LAN stream port unavailable");
            currentOutputKey="lan";
        } else {
            if(SE::GetSampleRate()!=48000)return fail("Hi-Fi requires 48 kHz");
            currentGain=std::min(currentGain,1.f);
            SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
            if(!exclusive.start(devId)){
                std::cerr<<"WASAPI startup "<<exclusive.status().dump()<<'\n';
                return fail("WASAPI exclusive unavailable");
            }
            exclusiveSelected=true;
            hardwareId=devId;
            currentOutputKey=devId?"sys:"+std::to_string(devId):"default";
        }
        SE::SetGameObjectOutputBusVolume(emitter,AK_INVALID_GAME_OBJECT,currentGain);
        std::cerr<<"ms="<<GetTickCount64()<<" output="<<mode<<" id="<<devId<<'\n';
        return response(true);
    }
    ~Engine(){
        releaseOutput();
        recorder.stop();
        if(sound){ SE::StopAll();SE::RenderAudio();SE::ClearBanks();SE::UnregisterAllGameObj(); }
        if(music) AK::MusicEngine::Term();
        if(sound) SE::Term();
        diagnostics.drain();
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
            engine.monitorOutput();
            ExtraHandlers extra{
                [&]{return engine.getDevicesJson();},
                [&](const std::string& body){return engine.setOutputJson(body);},
                [&]{return engine.getStatusJson();},
                [&](bool start){return engine.record(start);}
            };
            ok=serve([&](Command c){return engine.apply(c);},[]{diagnostics.drain();return quit.load();},extra);
        } catch(...){quit=true;audio.join();throw;}
        quit=true;audio.join();
        return ok?0:1;
    } catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
