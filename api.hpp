#pragma once
#include <cstdint>
#include <functional>
#include <string>

enum class Op { Event, State, Rtpc, Stop, Switch, Gain };
struct Command {
    Op op;
    uint32_t id=0, state=0;
    float value=0;
};
struct Result {
    bool ok;
    uint32_t code;
    uint32_t playing=0;
};
struct ExtraHandlers {
    std::function<std::string()> getDevices;
    std::function<std::string(const std::string&)> setOutput;
};
using Handler=std::function<Result(Command)>;
bool serve(Handler handle, const std::function<bool()>& quitting, ExtraHandlers extra = {});
