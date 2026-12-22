#pragma once

// Two-line loadouts for the army tools. "faction<0x1f>header" names the faction,
// which casters need to find their spells; otherwise the caller's name is used.

#include "parser/unit_parser.hpp"

#include <fstream>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace battle {

struct LoadoutLines {
    std::string faction, header, weapons;
    std::optional<Unit> parse() const { return UnitParser::parse_unit(header, weapons, faction); }
};

inline std::vector<LoadoutLines> read_loadout_lines(const std::string& path, const std::string& faction) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    std::vector<LoadoutLines> out;
    std::string line, header;
    while (std::getline(in, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) { header.clear(); continue; }
        if (header.empty()) { header = line; continue; }
        const auto bar = header.find('\x1f');
        if (bar == header.npos) out.push_back({faction, header, line});
        else out.push_back({header.substr(0, bar), header.substr(bar + 1), line});
        header.clear();
    }
    return out;
}

} // namespace battle
