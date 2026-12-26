#pragma once
#include <cstdint>
#include <functional>
#include <string>

enum class Op { Event, State, Rtpc, Stop, Switch, Gain, Pause, Resume, Fade };
struct Command {
    Op op;
    uint32_t id=0, state=0;
    float value=0;
    bool main=false;
    uint32_t durationMs=1500;
};
struct Result {
    bool ok;
    uint32_t code;
    uint32_t playing=0;
};
struct ExtraHandlers {
    std::function<std::string()> getDevices;
    std::function<std::string(const std::string&)> setOutput;
    std::function<std::string()> getStatus;
    std::function<std::string(bool)> recording;
};
using Handler=std::function<Result(Command)>;
bool serve(Handler handle, const std::function<bool()>& quitting, ExtraHandlers extra = {});
