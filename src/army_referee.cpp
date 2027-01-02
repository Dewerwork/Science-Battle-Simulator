// army_referee - plays one full game with a person, a table of real dice, or both
// (see army/army_battle.hpp and docs/REFEREE.md)
//
// Usage: army_referee <units.txt> <armies.txt> [options]
//   units.txt   loadouts, two lines each
//   armies.txt  two lines, one army each, as for army_battles
//   --human a|b|both   those sides are played by a person; the rest by the AI
//   --dice outside     every roll of the game is asked for, not made here
//   --table <file>     terrain and objectives; without it a random table from the seed
//   --seed <n>         for the random table, the AI's guesses and dice made here
//   --resume <file>    carry on a game written by "save"
//
// It writes one JSON object per line and reads one answer per line:
//   {"t":"setup"...}   the table and the units, once
//   {"t":"state"...}   where everything is, before every question
//   {"t":"say"...}     what happened, in words
//   {"t":"act","what":"shoot","unit":3,"foe":9}   a unit starts something, before its dice (foe -1: none)
//   {"t":"roll","n":3,"why":"hit","need":4,"unit":3}     answer: dice 2 4 6
//   {"t":"roll","n":1,"why":"test","need":5,"unit":9,"rule":"Regeneration","does":"ignores the wound","die":2,"of":9}
//   {"t":"ask","what":"deploy_unit","side":0,"units":[..]}                   answer: unit 3
//   {"t":"ask","what":"activate_unit","side":0,"units":[..],"delay":[..]}    answer: unit 3 | delay 3
//   {"t":"ask","what":"deploy_spot","unit":3,"depth":12}                     answer: at 30.5 6
//   {"t":"ask","what":"order","unit":3,"reach":[6,12,12],"free":0,"carried":false,"cast":false,"board":[]}
//                      ("aircraft":true: one that may only Advance, over everything, even while Shaken)
//                      answer: hold | hold 30 14 | advance 30 14 | rush 30 20 | charge 9 | board 4 | cast | stay
//   {"t":"ask","what":"targets","unit":3,"units":[9,11]}     answer: shoot 9 | shoot 9 11 | shoot none
//   {"t":"ask","what":"ambush"|"scout"|"leave"|"withdraw","unit":3}, {..."strike_back","unit":3,"foe":9}
//                      answer: yes | no
//   {"t":"ask","what":"load"|"coordinate","unit":4,"units":[..]}, {..."redeploy"|"activate_again","side":0,"units":[..]}
//                      answer: unit 3 | none
//   {"t":"ask","what":"arrive"|"return"|"vanguard","unit":3}                 answer: at 30.5 6 | none
//   {"t":"ask","what":"spawn"|"split","unit":12,"at":[30,20],"reach":[2.9,5.1]}   answer: at 33 24 | none
//                      unit 12 is new; its middle goes that far from "at", in the direction of the answer
//   {"t":"refused","why":".."}   the answer can't be done; the question is asked again
//   {"t":"end"...}     the result
// In place of an answer: "undo" (back to the start of the last activation),
// "save <file>" and "quit".

#include "army/army_battle.hpp"
#include "army/loadout_lines.hpp"
#include "core/faction_rules.hpp"

#include <cctype>
#include <deque>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <streambuf>
#include <string>

using namespace battle;

namespace {

struct Quit {};
struct Rewind {};

std::string quoted(std::string_view text) {
    std::string out = "\"";
    for (const char c : text) {
        if (c == '"' || c == '\\') { out += '\\'; out += c; }
        else if (c == '\n') out += "\\n";
        else if (static_cast<unsigned char>(c) < 0x20) out += ' ';
        else out += c;
    }
    return out + '"';
}

const char* yes(bool b) { return b ? "true" : "false"; }

template <class T> std::string list(const std::vector<T>& values) {
    std::ostringstream out;
    out << '[';
    for (size_t k = 0; k < values.size(); ++k) out << (k ? "," : "") << values[k];
    out << ']';
    return out.str();
}

// Everything that comes from outside, in order: with the same answers the game goes the
// same way, which is how a game is saved, resumed and taken back.
class Answers {
public:
    std::vector<std::string> given;
    u64 seed = 1;
    std::function<void()> show;        // writes the state

    bool live() const { return next_ >= given.size(); }
    void restart() { next_ = 0; marks_.clear(); }
    void mark() { if (marks_.empty() || marks_.back() != next_) marks_.push_back(next_); }
    void tell(const std::string& json) const { if (live()) std::cout << json << std::endl; }

    // The words of the next answer to `question`.
    std::vector<std::string> ask(const std::string& question) {
        for (;;) {
            std::string line;
            if (!live()) line = given[next_];
            else {
                if (show) show();
                std::cout << question << std::endl;
                if (!std::getline(std::cin, line)) throw Quit{};
                if (!line.empty() && line.back() == '\r') line.pop_back();
            }
            std::istringstream in(line);
            std::vector<std::string> words;
            for (std::string w; in >> w;) words.push_back(w);
            if (words.empty()) continue;
            if (words[0] == "quit") throw Quit{};
            if (words[0] == "save") {
                if (words.size() < 2 || !save(line.substr(line.find(words[1])))) refuse("that file can't be written");
                else tell("{\"t\":\"saved\"}");
                continue;
            }
            if (words[0] == "undo") {
                size_t to = given.size();
                for (const size_t m : marks_) if (m < next_) to = m;
                if (to == given.size()) { refuse("there is nothing to take back"); continue; }
                given.resize(to);
                throw Rewind{};
            }
            if (live()) given.push_back(line);
            ++next_;
            return words;
        }
    }
    // The last answer made no sense: it is forgotten.
    void drop() {
        if (next_ == given.size()) given.pop_back();
        else given.erase(given.begin() + std::ptrdiff_t(next_) - 1);
        --next_;
    }
    void refuse(const std::string& why) const { tell("{\"t\":\"refused\",\"why\":" + quoted(why) + "}"); }

    bool save(const std::string& path) const {
        std::ofstream out(path, std::ios::binary);
        out << "army_referee 3\nseed " << seed << '\n';
        for (const auto& line : given) out << line << '\n';
        return bool(out.flush());
    }
    void load(const std::string& path) {
        std::ifstream in(path);
        std::string line, word;
        if (!in || !std::getline(in, line) || line.rfind("army_referee ", 0) != 0) throw std::runtime_error("not a saved game: " + path);
        if (line.rfind("army_referee 3", 0) != 0) throw std::runtime_error("saved by an older version, which asked other questions: " + path);
        if (!(in >> word >> seed) || word != "seed") throw std::runtime_error("not a saved game: " + path);
        std::getline(in, line);
        given.clear();
        while (std::getline(in, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (!line.empty()) given.push_back(line);
        }
    }

private:
    size_t next_ = 0;
    std::vector<size_t> marks_;        // answers given when an activation or a choice of unit began
};

bool number(const std::string& word, f64& out) {
    try {
        size_t used = 0;
        out = std::stod(word, &used);
        return used == word.size() && std::isfinite(out);
    } catch (const std::exception&) { return false; }
}
bool index(const std::string& word, int& out) {
    f64 v = 0;
    if (!number(word, v) || v < -1 || v > 1e6 || v != std::floor(v)) return false;
    out = int(v);
    return true;
}

// A weapon's line in units.txt, by its name in lower case: `3x 24" atom-fuser cannon (A1, AP(4))`
// is kept as "atom-fuser cannon" -> `24", A1, AP(4)`. For telling a person what a roll is for.
std::map<std::string, std::string> weapon_profiles;

std::string lower(std::string text) {
    for (char& c : text) c = char(std::tolower(static_cast<unsigned char>(c)));
    return text;
}

void note_weapons(const std::string& line) {
    size_t at = 0;
    while (at < line.size()) {
        const size_t open = line.find('(', at);
        if (open == std::string::npos) break;
        size_t close = open, depth = 0;
        for (; close < line.size(); ++close) {
            if (line[close] == '(') ++depth;
            else if (line[close] == ')' && --depth == 0) break;
        }
        if (close >= line.size()) break;
        std::string head = line.substr(at, open - at), reach;
        const size_t first = head.find_first_not_of(" ,");
        head = first == std::string::npos ? "" : head.substr(first);
        while (!head.empty() && head.back() == ' ') head.pop_back();
        size_t k = 0;
        while (k < head.size() && std::isdigit(static_cast<unsigned char>(head[k]))) ++k;
        if (k && k < head.size() && head[k] == 'x') head = head.substr(head.find_first_not_of(' ', k + 1) == std::string::npos ? head.size() : head.find_first_not_of(' ', k + 1));
        k = 0;
        while (k < head.size() && std::isdigit(static_cast<unsigned char>(head[k]))) ++k;
        if (k && k < head.size() && head[k] == '"') {
            reach = head.substr(0, k + 1) + ", ";
            head = head.substr(head.find_first_not_of(' ', k + 1) == std::string::npos ? head.size() : head.find_first_not_of(' ', k + 1));
        }
        if (!head.empty()) weapon_profiles[lower(head)] = reach + line.substr(open + 1, close - open - 1);
        at = close + 1;
    }
}

struct OutsideDice : DiceRoller::Source {
    Answers& answers;
    const DiceRoller* dice = nullptr;         // says what is rolled for
    std::function<int(const void*)> number;   // of the unit with this state, or -1
    std::function<std::string(int, std::string_view)> called;   // a rule, as that unit's book calls it
    explicit OutsideDice(Answers& a) : answers(a) {}
    void roll(u8* faces, u32 count, const char* why, u8 need) override {
        std::ostringstream q;
        q << "{\"t\":\"roll\",\"n\":" << count << ",\"why\":" << quoted(why) << ",\"need\":" << int(need);
        const DiceRoller::Subject* attack = dice ? dice->subject : nullptr;
        const DiceRoller::Note* note = dice ? dice->note : nullptr;
        const bool block = std::string_view(why) == "block", swing = block || std::string_view(why) == "hit";
        int unit = note ? number(note->who) : -1;
        if (unit < 0 && attack) unit = number(block ? attack->target : attack->attacker);
        if (unit >= 0) q << ",\"unit\":" << unit;
        if (note) {
            q << ",\"rule\":" << quoted(called(unit, note->rule)) << ",\"does\":" << quoted(note->does);
            if (note->of > 1) q << ",\"die\":" << note->at << ",\"of\":" << note->of;
        }
        if (swing && attack) {
            const Weapon& w = *static_cast<const Weapon*>(attack->weapon);
            const std::string name(w.name.view());
            const auto known = weapon_profiles.find(lower(name));
            std::ostringstream plain;
            if (w.range) plain << int(w.range) << "\", ";
            plain << "A" << int(w.attacks);
            if (w.ap) plain << ", AP(" << int(w.ap) << ")";
            q << ",\"weapon\":" << quoted(name) << ",\"profile\":" << quoted(known == weapon_profiles.end() ? plain.str() : known->second)
              << ",\"carried\":" << attack->count;
        }
        q << "}";
        for (;;) {
            const auto words = answers.ask(q.str());
            bool good = words.size() == count + 1 && words[0] == "dice";
            for (u32 k = 0; good && k < count; ++k) {
                int face = 0;
                good = index(words[k + 1], face) && face >= 1 && face <= 6;
                faces[k] = static_cast<u8>(face);
            }
            if (good) return;
            answers.drop();
            answers.refuse("answer with: dice and " + std::to_string(count) + " faces from 1 to 6");
        }
    }
};

struct Person : ArmyPlayer {
    Answers& answers;
    int side;
    Person(Answers& a, int s) : answers(a), side(s) {}

    Pick pick(bool deploying, const std::vector<size_t>& units, const std::vector<size_t>& can_delay) override {
        answers.mark();
        const std::string q = std::string("{\"t\":\"ask\",\"what\":\"") + (deploying ? "deploy_unit" : "activate_unit") +
            "\",\"side\":" + std::to_string(side) + ",\"units\":" + list(units) + (deploying ? "" : ",\"delay\":" + list(can_delay)) + "}";
        for (;;) {
            const auto words = answers.ask(q);
            int unit = -1;
            if (words.size() == 2 && (words[0] == "unit" || (words[0] == "delay" && !deploying)) && index(words[1], unit) && unit >= 0)
                return {size_t(unit), words[0] == "delay"};
            answers.drop();
            answers.refuse(deploying ? "answer with: unit and its number" : "answer with: unit or delay, and its number");
        }
    }
    Point spot(size_t unit, f64 depth) override {
        std::ostringstream q;
        q << "{\"t\":\"ask\",\"what\":\"deploy_spot\",\"unit\":" << unit << ",\"depth\":" << depth << "}";
        for (;;) {
            const auto words = answers.ask(q.str());
            Point p;
            if (words.size() == 3 && words[0] == "at" && number(words[1], p.x) && number(words[2], p.y)) return p;
            answers.drop();
            answers.refuse("answer with: at x y");
        }
    }
    Order order(size_t unit, const Options& options) override {
        std::ostringstream q;
        q << "{\"t\":\"ask\",\"what\":\"order\",\"unit\":" << unit << ",\"reach\":[" << options.reach[0] << "," << options.reach[1] << "," << options.reach[2]
          << "],\"free\":" << options.free << (options.aircraft ? ",\"aircraft\":true" : "") << ",\"carried\":" << yes(options.carried) << ",\"cast\":" << yes(options.can_cast) << ",\"board\":" << list(options.boards) << "}";
        for (;;) {
            const auto words = answers.ask(q.str());
            Order o;
            const auto& w = words[0];
            if (words.size() == 1 && w == "hold") return o;
            if (words.size() == 1 && w == "cast") { o.cast = true; return o; }
            if (words.size() == 3 && w == "hold" && number(words[1], o.to.x) && number(words[2], o.to.y)) { o.shift = true; return o; }
            if (words.size() == 2 && w == "board" && index(words[1], o.board) && o.board >= 0) return o;
            if (words.size() == 1 && w == "stay") { o.kind = Plan::IDLE; return o; }
            if (words.size() == 3 && (w == "advance" || w == "rush") && number(words[1], o.to.x) && number(words[2], o.to.y)) {
                o.kind = w == "rush" ? Plan::RUSH : Plan::ADVANCE;
                return o;
            }
            if (words.size() == 2 && w == "charge" && index(words[1], o.foe) && o.foe >= 0) { o.kind = Plan::CHARGE; return o; }
            answers.drop();
            answers.refuse("answer with: hold, hold x y, advance x y, rush x y, charge or board and a unit's number, cast, or stay");
        }
    }
    std::array<int, 2> targets(size_t unit, const std::vector<int>& in_reach) override {
        const std::string q = "{\"t\":\"ask\",\"what\":\"targets\",\"unit\":" + std::to_string(unit) + ",\"units\":" + list(in_reach) + "}";
        for (;;) {
            const auto words = answers.ask(q);
            std::array<int, 2> out{-1, -1};
            if (words.size() == 2 && words[0] == "shoot" && words[1] == "none") return out;
            if ((words.size() == 2 || words.size() == 3) && words[0] == "shoot" && index(words[1], out[0]) && out[0] >= 0 &&
                (words.size() == 2 || (index(words[2], out[1]) && out[1] >= 0))) return out;
            answers.drop();
            answers.refuse("answer with: shoot and one or two units' numbers, or shoot none");
        }
    }
    bool agrees(Question question, size_t unit, int foe) override {
        const char* what = question == Question::AMBUSH ? "ambush" : question == Question::SCOUT ? "scout" : question == Question::STRIKE_BACK ? "strike_back"
            : question == Question::LEAVE ? "leave" : "withdraw";
        const std::string q = "{\"t\":\"ask\",\"what\":" + quoted(what) + ",\"unit\":" + std::to_string(unit) + (foe < 0 ? "" : ",\"foe\":" + std::to_string(foe)) + "}";
        for (;;) {
            const auto words = answers.ask(q);
            if (words.size() == 1 && (words[0] == "yes" || words[0] == "no")) return words[0] == "yes";
            answers.drop();
            answers.refuse("answer with: yes or no");
        }
    }
    int choose(Choice choice, const std::vector<size_t>& units, int about) override {
        if (choice == Choice::AGAIN || choice == Choice::COORDINATE) answers.mark();
        const char* what = choice == Choice::LOAD ? "load" : choice == Choice::REDEPLOY ? "redeploy" : choice == Choice::COORDINATE ? "coordinate" : "activate_again";
        const std::string q = "{\"t\":\"ask\",\"what\":" + quoted(what) + (about < 0 ? ",\"side\":" + std::to_string(side) : ",\"unit\":" + std::to_string(about)) +
            ",\"units\":" + list(units) + "}";
        for (;;) {
            const auto words = answers.ask(q);
            int unit = -1;
            if (words.size() == 1 && words[0] == "none") return -1;
            if (words.size() == 2 && words[0] == "unit" && index(words[1], unit) && unit >= 0) return unit;
            answers.drop();
            answers.refuse("answer with: unit and its number, or none");
        }
    }
    std::optional<Point> place(Place place, size_t unit, const Around& around) override {
        const char* what = place == Place::ARRIVE ? "arrive" : place == Place::RETURN ? "return" : place == Place::VANGUARD ? "vanguard" : place == Place::SPAWN ? "spawn" : "split";
        std::ostringstream at;
        if (around.far > 0) at << ",\"at\":[" << around.middle.x << "," << around.middle.y << "],\"reach\":[" << around.near << "," << around.far << "]";
        const std::string q = "{\"t\":\"ask\",\"what\":" + quoted(what) + ",\"unit\":" + std::to_string(unit) + at.str() + "}";
        for (;;) {
            const auto words = answers.ask(q);
            Point p;
            if (words.size() == 1 && words[0] == "none") return std::nullopt;
            if (words.size() == 3 && words[0] == "at" && number(words[1], p.x) && number(words[2], p.y)) return p;
            answers.drop();
            answers.refuse("answer with: at x y, or none");
        }
    }
    void refuse(const std::string& why) override { answers.refuse(why); }
};

// The engine's play-by-play, a line at a time.
class Telling : public std::streambuf {
public:
    explicit Telling(const Answers& a) : answers_(a) {}
protected:
    int overflow(int c) override {
        if (c == '\n') {
            const auto from = line_.find_first_not_of(' ');
            if (from != line_.npos) answers_.tell("{\"t\":\"say\",\"text\":" + quoted(line_.substr(from)) + "}");
            line_.clear();
        } else if (c != EOF) line_ += char(c);
        return c;
    }
private:
    const Answers& answers_;
    std::string line_;
};

std::deque<std::string> terrain_names;

Table read_table(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    Table table;
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream words(line);
        std::string kind;
        if (!(words >> kind) || kind[0] == '#') continue;
        if (kind == "objective") {
            Point p;
            if (!(words >> p.x >> p.y)) throw std::runtime_error("bad objective: " + line);
            table.objectives.push_back(p);
        } else if (kind == "terrain") {
            // terrain <name> <effects: any of sight,cover,difficult,dangerous> <x0> <y0> <x1> <y1>
            std::string name, effects;
            Terrain t{nullptr, 0, 0, 0, 0, 0};
            if (!(words >> name >> effects >> t.x0 >> t.y0 >> t.x1 >> t.y1) || t.x1 <= t.x0 || t.y1 <= t.y0) throw std::runtime_error("bad terrain: " + line);
            std::istringstream parts(effects);
            for (std::string e; std::getline(parts, e, ',');) {
                if (e == "sight") t.effects |= Terrain::SIGHT;
                else if (e == "cover") t.effects |= Terrain::COVER;
                else if (e == "difficult") t.effects |= Terrain::DIFFICULT;
                else if (e == "dangerous") t.effects |= Terrain::DANGEROUS;
                else if (e != "none") throw std::runtime_error("unknown terrain effect: " + e);
            }
            t.name = terrain_names.emplace_back(name).c_str();
            table.terrain.push_back(t);
        } else throw std::runtime_error("bad line in the table: " + line);
    }
    if (table.objectives.empty()) throw std::runtime_error("the table has no objectives");
    return table;
}

std::string setup_json(const Table& table, const std::array<std::vector<ArmyUnit>, 2>& armies) {
    std::ostringstream out;
    out << "{\"t\":\"setup\",\"width\":" << Table::WIDTH << ",\"depth\":" << Table::DEPTH << ",\"zone\":" << Table::ZONE << ",\"rounds\":" << int(MAX_ROUNDS) << ",\"terrain\":[";
    for (size_t k = 0; k < table.terrain.size(); ++k) {
        const auto& t = table.terrain[k];
        out << (k ? "," : "") << "{\"name\":" << quoted(t.name) << ",\"x0\":" << t.x0 << ",\"y0\":" << t.y0 << ",\"x1\":" << t.x1 << ",\"y1\":" << t.y1
            << ",\"sight\":" << yes(t.has(Terrain::SIGHT)) << ",\"cover\":" << yes(t.has(Terrain::COVER)) << ",\"difficult\":" << yes(t.has(Terrain::DIFFICULT))
            << ",\"dangerous\":" << yes(t.has(Terrain::DANGEROUS)) << "}";
    }
    out << "],\"objectives\":[";
    for (size_t k = 0; k < table.objectives.size(); ++k) out << (k ? "," : "") << "[" << table.objectives[k].x << "," << table.objectives[k].y << "]";
    out << "],\"units\":[";
    size_t id = 0;
    for (const auto& [kit, side, from] : army_slots(armies[0], armies[1])) {
        const auto& u = *kit;
        out << (id ? "," : "") << "{\"id\":" << id << ",\"side\":" << side << ",\"entry\":" << u.entry << ",\"hero_entry\":" << u.hero_entry
            << ",\"name\":" << quoted(u.parts[0].unit->name.view());
        if (u.part_count > 1) out << ",\"hero\":" << quoted(u.parts[1].unit->name.view());
        if (u.aircraft) out << ",\"aircraft\":true";
        if (from >= 0) out << ",\"from\":" << from;             // not there until that unit brings it with Spawn or Split
        out << ",\"models\":" << int(u.body.model_count) << ",\"wounds\":" << int(u.body.total_wounds()) << ",\"points\":" << u.points << "}";
        ++id;
    }
    out << "]}";
    return out.str();
}

std::string state_json(const ArmyState& s) {
    std::ostringstream out;
    out << "{\"t\":\"state\",\"round\":" << s.round << ",\"owner\":" << list(s.owner) << ",\"units\":[";
    for (size_t i = 0; i < s.units.size(); ++i) {
        const auto& f = s.units[i];
        out << (i ? "," : "") << "{\"id\":" << i << ",\"where\":";
        if (f.unborn) out << "\"unborn\"";
        else if (f.out()) out << "\"out\"";
        else if (f.carrier >= 0) out << "\"carried\",\"carrier\":" << f.carrier;
        else if (f.reserve) out << "\"reserve\"";
        else if (f.scout || (f.at.x == 0 && f.at.y == 0)) out << "\"waiting\"";      // not deployed yet
        else out << "\"table\",\"x\":" << f.at.x << ",\"y\":" << f.at.y << ",\"radius\":" << f.radius;
        out << ",\"models\":" << (f.unborn ? 0 : int(f.state.alive_count)) << ",\"wounds\":" << (f.unborn ? 0 : f.left) << ",\"shaken\":" << yes(f.state.is_shaken())
            << ",\"fatigued\":" << yes(f.state.is_fatigued) << ",\"done\":" << yes(f.done) << "}";
    }
    out << "]}";
    return out.str();
}

int run(int argc, char** argv) {
    std::vector<std::string> args;
    std::string table_path, resume_path;
    std::array<bool, 2> human{false, false};
    bool outside = false;
    Answers answers;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        const auto value = [&]() -> std::string {
            if (++i >= argc) throw std::runtime_error(a + " needs a value");
            return argv[i];
        };
        if (a == "--human") {
            const auto who = value();
            if (who != "a" && who != "b" && who != "both") throw std::runtime_error("--human takes a, b or both");
            human = {who != "b", who != "a"};
        } else if (a == "--dice") {
            const auto where = value();
            if (where != "outside" && where != "inside") throw std::runtime_error("--dice takes outside or inside");
            outside = where == "outside";
        } else if (a == "--table") table_path = value();
        else if (a == "--seed") answers.seed = std::stoull(value());
        else if (a == "--resume") resume_path = value();
        else if (a.starts_with("--")) throw std::runtime_error("unknown option " + a);
        else args.push_back(a);
    }
    if (args.size() != 2) throw std::runtime_error("needs the units and the armies");
    if (!resume_path.empty()) answers.load(resume_path);
    initialize_faction_rules();
    register_movement_rules();
    const auto lines = read_loadout_lines(args[0], "army");
    {
        std::ifstream in(args[0]);
        for (std::string line; std::getline(in, line);)
            if (!line.empty() && line.find('\x1f') == std::string::npos) note_weapons(line);
        const auto listed = weapon_profiles;
        for (const auto& u : spawned_units) note_weapons(std::string(u.weapons));
        for (const auto& [name, profile] : listed) weapon_profiles[name] = profile;
    }
    std::array<std::vector<ArmyUnit>, 2> armies;
    std::array<std::vector<std::string>, 2> headers;      // of every entry: the line with its rules
    {
        std::ifstream in(args[1]);
        if (!in) throw std::runtime_error("cannot open " + args[1]);
        size_t side = 0;
        for (std::string line; side < 2 && std::getline(in, line);) {
            std::vector<ArmyEntry> army;
            std::istringstream words(line);
            for (std::string w; words >> w;) {
                const auto at = w.find('>');
                const size_t id = std::stoul(w.substr(0, at));
                if (id >= lines.size()) throw std::runtime_error("no such loadout: " + w);
                army.push_back({&lines[id], at == w.npos ? -1 : std::stoi(w.substr(at + 1))});
            }
            if (army.empty()) continue;
            for (const auto& e : army)
                if (e.host >= int(army.size()) || (e.host >= 0 && army[size_t(e.host)].host >= 0)) throw std::runtime_error("bad attachment in: " + line);
            for (const auto& e : army) headers[side].push_back(e.lines->header);
            armies[side++] = make_army(army);
        }
        if (side < 2) throw std::runtime_error("the armies file needs two armies");
    }
    Table table;
    if (!table_path.empty()) table = read_table(table_path);
    else {
        DiceRoller dice(answers.seed * 2654435761u + 17);
        table.set_up(dice);
    }
    std::cout << setup_json(table, armies) << std::endl;

    for (;;) {
        try {
            answers.restart();
            DiceRoller dice(answers.seed * 1000003 + 1), guesses(answers.seed * 1000003 + 2);
            OutsideDice source(answers);
            source.dice = &dice;
            if (outside) dice.source = &source;
            ArmyBattle battle(dice, armies[0], armies[1]);
            source.number = [&](const void* who) {
                const auto& units = battle.state().units;
                for (size_t i = 0; who && i < units.size(); ++i) if (&units[i].state == who) return int(i);
                return -1;
            };
            // Rules that do the same share one name in the engine.
            source.called = [&](int unit, std::string_view rule) {
                if (unit < 0) return std::string(rule);
                const auto& kit = *battle.state().units[size_t(unit)].kit;
                const auto& army = headers[size_t(battle.state().units[size_t(unit)].side)];
                const std::string own = !kit.header.empty() ? kit.header : army[size_t(kit.entry)] + (kit.hero_entry >= 0 ? army[size_t(kit.hero_entry)] : "");
                for (const auto& [name, other] : {std::pair{"Plaguebound", "Self-Repair"}, {"Steadfast", "Honor Code"}})
                    if (rule == name && own.find(name) == own.npos && own.find(other) != own.npos) return std::string(other);
                return std::string(rule);
            };
            battle.table = &table;
            battle.guesses = &guesses;
            Person people[2] = {Person(answers, 0), Person(answers, 1)};
            for (size_t k : {0u, 1u}) if (human[k]) battle.players[k] = &people[k];
            Telling telling(answers);
            std::ostream told(&telling);
            battle.trace = &told;
            battle.watch = [&](const ArmyState&, size_t) { answers.mark(); };
            battle.doing = [&](const char* what, int unit, int foe) {
                answers.tell("{\"t\":\"act\",\"what\":\"" + std::string(what) + "\",\"unit\":" + std::to_string(unit) + ",\"foe\":" + std::to_string(foe) + "}");
            };
            answers.show = [&] { std::cout << state_json(battle.state()) << std::endl; };
            const auto result = battle.play();
            answers.show = nullptr;
            std::cout << state_json(battle.state()) << std::endl;
            std::cout << "{\"t\":\"end\",\"objectives\":[" << result.objectives[0] << "," << result.objectives[1] << "],\"winner\":" << result.winner()
                      << ",\"points_lost\":[" << result.points_lost[0] << "," << result.points_lost[1] << "]}" << std::endl;
            return 0;
        } catch (const Rewind&) {
            answers.show = nullptr;
            std::cout << "{\"t\":\"rewound\"}" << std::endl;
        } catch (const Quit&) {
            return 0;
        }
    }
}

} // namespace

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "Usage: " << argv[0] << " <units.txt> <armies.txt> [--human a|b|both] [--dice outside]\n"
                     "       [--table <file>] [--seed <n>] [--resume <file>]\n";
        return 1;
    }
    try {
        return run(argc, argv);
    } catch (const std::exception& e) {
        std::cerr << "army_referee: " << e.what() << '\n';
        return 1;
    }
}
