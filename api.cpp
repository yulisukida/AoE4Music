#include "api.hpp"
#include "httplib.h"
#include "json.hpp"
#include <charconv>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <cmath>
#include <iostream>
using Json=nlohmann::json;

static uint32_t id(const Json& j, const char* key) {
    const auto& v=j.at(key);
    if(!v.is_number_unsigned() || v.get<uint64_t>()>UINT32_MAX || v==0)
        throw std::invalid_argument(key);
    return v.get<uint32_t>();
}

bool serve(Handler handle,const std::function<bool()>& quitting, ExtraHandlers extra) {
    int port=8765;
    if(const char* env=std::getenv("IMPERIAL_OPUS_PORT"); env && *env){
        auto end=env+std::strlen(env);
        auto parsed=std::from_chars(env,end,port);
        if(parsed.ec!=std::errc{} || parsed.ptr!=end || port<1 || port>65535){
            std::cerr<<"Invalid IMPERIAL_OPUS_PORT\n";return false;
        }
    }
    const auto host="127.0.0.1:"+std::to_string(port);
    auto local=[&](const httplib::Request& req,httplib::Response& res){
        if(!req.has_header("Origin") && req.get_header_value("Host")==host)return true;
        res.status=403;
        res.set_content("{\"error\":\"local clients only\"}","application/json");
        return false;
    };
    httplib::Server app;
    app.new_task_queue=[] {return new httplib::ThreadPool(4);};
    app.set_payload_max_length(4096);
    app.set_read_timeout(3,0);
    app.set_write_timeout(3,0);
    auto route=[&](const char* path,Op op){
        app.Post(path,[&,op](const httplib::Request& req,httplib::Response& res){
            auto reply=[&](int status,Json j){
                res.status=status;
                res.set_content(j.dump(),"application/json");
            };
            if(!local(req,res))return;
            Command c{op};
            try {
                if(op==Op::Fade || op==Op::Pause || op==Op::Resume){
                    auto j=req.body.empty()?Json::object():Json::parse(req.body);
                    if(!j.is_object())throw std::invalid_argument("object");
                    if(op==Op::Fade && j.contains("duration_ms")){
                        auto& ms=j.at("duration_ms");
                        if(!ms.is_number_unsigned() || ms.get<uint64_t>()>30000)
                            throw std::invalid_argument("duration_ms");
                        c.durationMs=ms.get<uint32_t>();
                    }
                } else if(op!=Op::Stop){
                    auto j=Json::parse(req.body);
                    if(op==Op::State || op==Op::Switch){
                        c.id=id(j,"group_id"); c.state=id(j,op==Op::State?"state_id":"switch_id");
                    } else if(op!=Op::Gain) c.id=id(j,"id");
                    if(op==Op::Event)c.main=j.value("main",false);
                    if(op==Op::Rtpc || op==Op::Gain){
                        auto& v=j.at("value");
                        if(!v.is_number() || !std::isfinite(c.value=v.get<float>()))
                            throw std::invalid_argument("value");
                    }
                }
            } catch(const std::exception&){
                reply(400,{{"error","invalid command parameters"}}); return;
            }
            auto result=handle(c);
            Json out={{"ok",result.ok},{"result",result.code}};
            if(op==Op::Event) out["playing_id"]=result.playing;
            reply(result.ok?200:422,out);
        });
    };
    route("/event",Op::Event); route("/state",Op::State);
    route("/rtpc",Op::Rtpc); route("/stop",Op::Stop);
    route("/switch",Op::Switch); route("/gain",Op::Gain);
    route("/pause",Op::Pause); route("/resume",Op::Resume); route("/fade",Op::Fade);
    app.Get("/status",[&](const httplib::Request& req,httplib::Response& res){
        if(!local(req,res))return;
        res.status=extra.getStatus?200:422;
        res.set_header("Cache-Control","no-store");
        res.set_content(extra.getStatus?extra.getStatus():"{\"ok\":false,\"error\":\"unsupported\"}","application/json");
    });
    app.Get("/devices",[&](const httplib::Request& req,httplib::Response& res){
        if(!local(req,res))return;
        res.status=200;
        res.set_content(extra.getDevices?extra.getDevices():"{\"devices\":[]}","application/json");
    });
    app.Post("/record",[&](const httplib::Request& req,httplib::Response& res){
        if(!local(req,res))return;
        bool start;
        try { start=Json::parse(req.body).at("start").get<bool>(); }
        catch(const std::exception&){
            res.status=400;res.set_content("{\"error\":\"expected start boolean\"}","application/json");return;
        }
        if(!extra.recording){res.status=422;res.set_content("{\"ok\":false}","application/json");return;}
        auto out=extra.recording(start);
        res.status=Json::parse(out).at("ok").get<bool>()?200:422;
        res.set_content(out,"application/json");
    });
    app.Post("/output",[&](const httplib::Request& req,httplib::Response& res){
        if(!local(req,res))return;
        std::string out=extra.setOutput?extra.setOutput(req.body):"{\"ok\":false,\"error\":\"unsupported\"}";
        res.status=Json::parse(out).at("ok").get<bool>()?200:422;
        res.set_content(out,"application/json");
    });
    if(!app.bind_to_port("127.0.0.1",port)) {
        std::cerr<<"Cannot bind "<<host<<'\n';return false;
    }
    std::atomic_bool done=false;
    std::thread shutdown([&]{
        while(!done){
            if(quitting() && app.is_running()){app.stop();break;}
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    });
    bool ok=app.listen_after_bind();
    done=true;shutdown.join();return ok;
}
