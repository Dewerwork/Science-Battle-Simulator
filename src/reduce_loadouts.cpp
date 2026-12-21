// reduce_loadouts - C++ version of docs/reduce_loadouts_by_bucket.py
//
// Merges loadouts the simulator plays identically into one bucket and keeps
// the cheapest member of each bucket. The bucket key, the [BKT:] tags, the
// output layout and the member list are the same as the Python reducer's, so
// either tool can be used and the results agree line for line.
//
// The Python script loads the whole merged JSON into memory (about 35 GB for
// the full 10M-loadout set). This tool streams the input twice instead:
//   pass 1 parses every loadout, hashes its bucket key and keeps a few numbers
//          per bucket (cheapest member, count, points range);
//   pass 2 reads the input again and writes each bucket's representative,
//          plus one row per loadout to the member list.
// Memory is roughly 60 bytes per bucket plus 4 bytes per loadout.
//
// Input: all_factions_merged.json (merge_all_factions.py), a .txt loadout
// file, or an opr_pipeline output directory (its *.final.merged.txt files are
// read and tagged with [FID:] the way merge_all_factions.py does, so that
// step and its 1 GB file can be skipped).

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <functional>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace fs = std::filesystem;

namespace {

// =============================================================================
// SHA-1 (the Python script tags buckets with sha1(key)[:8])
// =============================================================================

struct Sha1 {
    static std::array<uint8_t, 20> digest(std::string_view data) {
        uint32_t h[5] = {0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0};
        const auto* p = reinterpret_cast<const uint8_t*>(data.data());
        size_t n = data.size();
        size_t full = n / 64;
        for (size_t i = 0; i < full; ++i) compress(h, p + 64 * i);
        // Tail: remaining bytes, 0x80, zeros, 64-bit big-endian bit length.
        uint8_t tail[128] = {0};
        size_t rest = n - full * 64;
        std::memcpy(tail, p + full * 64, rest);
        tail[rest] = 0x80;
        size_t tail_len = rest + 9 <= 64 ? 64 : 128;
        uint64_t bits = static_cast<uint64_t>(n) * 8;
        for (int i = 0; i < 8; ++i) tail[tail_len - 1 - i] = static_cast<uint8_t>(bits >> (8 * i));
        compress(h, tail);
        if (tail_len == 128) compress(h, tail + 64);
        std::array<uint8_t, 20> out{};
        for (int i = 0; i < 5; ++i)
            for (int j = 0; j < 4; ++j) out[4 * i + j] = static_cast<uint8_t>(h[i] >> (24 - 8 * j));
        return out;
    }

    static inline uint32_t rol(uint32_t v, int s) { return (v << s) | (v >> (32 - s)); }

    static void compress(uint32_t h[5], const uint8_t* block) {
        uint32_t w[80];
        for (int i = 0; i < 16; ++i)
            w[i] = (uint32_t(block[4 * i]) << 24) | (uint32_t(block[4 * i + 1]) << 16) |
                   (uint32_t(block[4 * i + 2]) << 8) | uint32_t(block[4 * i + 3]);
        for (int i = 16; i < 80; ++i) w[i] = rol(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4];
        for (int i = 0; i < 80; ++i) {
            uint32_t f, k;
            if (i < 20) { f = (b & c) | (~b & d); k = 0x5A827999; }
            else if (i < 40) { f = b ^ c ^ d; k = 0x6ED9EBA1; }
            else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8F1BBCDC; }
            else { f = b ^ c ^ d; k = 0xCA62C1D6; }
            uint32_t t = rol(a, 5) + f + e + k + w[i];
            e = d; d = c; c = rol(b, 30); b = a; a = t;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e;
    }

    // First 8 hex digits, upper case, as a number (hex text is made on output).
    static uint32_t tag(std::string_view data) {
        auto d = digest(data);
        return (uint32_t(d[0]) << 24) | (uint32_t(d[1]) << 16) | (uint32_t(d[2]) << 8) | uint32_t(d[3]);
    }
};

std::string hex8(uint32_t v) {
    char buf[9];
    std::snprintf(buf, sizeof buf, "%08X", v);
    return buf;
}

// =============================================================================
// Python string helpers (ASCII semantics; the army data is ASCII)
// =============================================================================

inline bool is_space(unsigned char c) {
    // str.split()/strip() whitespace in the ASCII range
    return c == ' ' || (c >= 0x09 && c <= 0x0d) || (c >= 0x1c && c <= 0x1f);
}
inline bool is_digit(char c) { return c >= '0' && c <= '9'; }
inline bool is_hex(char c) { return is_digit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }
inline char lower(char c) { return (c >= 'A' && c <= 'Z') ? char(c - 'A' + 'a') : c; }
inline char upper(char c) { return (c >= 'a' && c <= 'z') ? char(c - 'a' + 'A') : c; }

std::string_view strip(std::string_view s) {
    size_t b = 0, e = s.size();
    while (b < e && is_space(s[b])) ++b;
    while (e > b && is_space(s[e - 1])) --e;
    return s.substr(b, e - b);
}

std::string_view rstrip(std::string_view s) {
    size_t e = s.size();
    while (e > 0 && is_space(s[e - 1])) --e;
    return s.substr(0, e);
}

// int() of a run of ASCII digits
long long to_int(std::string_view digits) {
    long long v = 0;
    for (char c : digits) v = v * 10 + (c - '0');
    return v;
}

// Split at commas outside parentheses; parts are stripped. keep_empty mirrors
// the Python helpers (parse_rules drops empty parts, the others keep them).
void split_top_level(std::string_view s, std::vector<std::string_view>& out, bool keep_empty) {
    out.clear();
    int depth = 0;
    size_t start = 0;
    for (size_t i = 0; i < s.size(); ++i) {
        char c = s[i];
        if (c == '(') ++depth;
        else if (c == ')') --depth;
        else if (c == ',' && depth == 0) {
            auto part = strip(s.substr(start, i - start));
            if (keep_empty || !part.empty()) out.push_back(part);
            start = i + 1;
        }
    }
    auto part = strip(s.substr(start));
    if (!part.empty()) out.push_back(part);
}

// " ".join(s.lower().split())
std::string collapse_lower(std::string_view s) {
    std::string out;
    out.reserve(s.size());
    bool pending_space = false;
    for (char c : s) {
        if (is_space(static_cast<unsigned char>(c))) { pending_space = !out.empty(); continue; }
        if (pending_space) { out.push_back(' '); pending_space = false; }
        out.push_back(lower(c));
    }
    return out;
}

// "".join(rule.split("(", 1)[0].lower().split())
std::string rule_token(std::string_view rule) {
    auto p = rule.find('(');
    if (p != std::string_view::npos) rule = rule.substr(0, p);
    std::string out;
    for (char c : rule)
        if (!is_space(static_cast<unsigned char>(c))) out.push_back(lower(c));
    return out;
}

// Rules the unit parser drops as no-ops (UnitParser excluded_noop_rule).
bool is_noop_rule(const std::string& token) {
    static const char* kNoop[] = {"ignorescover", "ignorescoverwhenshooting", "transport",
                                  "groundeddefense", "groundeddefenseaura", "groundedevasion"};
    for (auto* n : kNoop)
        if (token == n) return true;
    return false;
}

// Sorted, de-duplicated canonical rules joined by sep.
std::string normalize_rules(const std::vector<std::string_view>& rules, char sep) {
    std::vector<std::string> norm;
    norm.reserve(rules.size());
    for (auto r : rules) {
        if (is_noop_rule(rule_token(r))) continue;
        norm.push_back(collapse_lower(r));
    }
    std::sort(norm.begin(), norm.end());
    norm.erase(std::unique(norm.begin(), norm.end()), norm.end());
    std::string out;
    for (size_t i = 0; i < norm.size(); ++i) {
        if (i) out.push_back(sep);
        out += norm[i];
    }
    return out;
}

bool has_caster_rule(const std::vector<std::string_view>& rules) {
    for (auto r : rules)
        if (rule_token(r) == "caster") return true;
    return false;
}

// Match "[TAG:hex+]" at s[i]; returns the end index or 0.
size_t match_tag(std::string_view s, size_t i, std::string_view tag) {
    if (i + tag.size() + 2 > s.size() || s[i] != '[' || s.substr(i + 1, tag.size()) != tag) return 0;
    size_t j = i + 1 + tag.size();
    size_t h = j;
    while (j < s.size() && is_hex(s[j])) ++j;
    if (j == h || j >= s.size() || s[j] != ']') return 0;
    return j + 1;
}

// re.sub(r"\s*\[(?:UID|BKT|FID):[0-9A-Fa-f]+\]", "", name).strip()
std::string base_name(std::string_view name) {
    std::string out;
    size_t last_end = 0;  // out.size() at the end of the last removed tag
    for (size_t i = 0; i < name.size();) {
        size_t e = 0;
        if (name[i] == '[') {
            e = match_tag(name, i, "UID:");
            if (!e) e = match_tag(name, i, "BKT:");
            if (!e) e = match_tag(name, i, "FID:");
        }
        if (e) {
            while (out.size() > last_end && is_space(static_cast<unsigned char>(out.back()))) out.pop_back();
            last_end = out.size();
            i = e;
        } else {
            out.push_back(name[i++]);
        }
    }
    return std::string(strip(out));
}

// First [TAG:hex] value in s, or empty. upper_case mirrors .upper().
std::string find_tag(std::string_view s, std::string_view tag, bool upper_case) {
    for (size_t i = 0; i < s.size(); ++i) {
        if (s[i] != '[') continue;
        if (size_t e = match_tag(s, i, tag)) {
            std::string v(s.substr(i + 1 + tag.size(), e - 2 - (i + tag.size())));
            if (upper_case) for (auto& c : v) c = upper(c);
            return v;
        }
    }
    return {};
}

// =============================================================================
// Loadout parsing (HEADER_RE / WEAPON_RE of the Python script)
// =============================================================================

struct Header {
    std::string_view name;   // m.group("name").strip()
    std::string_view size, quality, defense, points, rules;
};

// ^(?P<name>.+?)\s+\[(\d+)\]\s+Q(\d)\+\s+D(\d)\+\s+\|\s+(\d+)\s*pts\s+\|\s+(?P<rules>.*)$
bool match_header(std::string_view s, Header& h) {
    const size_t n = s.size();
    if (n == 0 || s.find('\n') != std::string_view::npos) return false;
    for (size_t i = 1; i < n; ++i) {
        if (!is_space(static_cast<unsigned char>(s[i]))) continue;
        size_t p = i;
        auto ws = [&](bool need) {
            size_t b = p;
            while (p < n && is_space(static_cast<unsigned char>(s[p]))) ++p;
            return !need || p > b;
        };
        auto lit = [&](char c) {
            if (p < n && s[p] == c) { ++p; return true; }
            return false;
        };
        auto digits = [&](std::string_view& out, bool single) {
            size_t b = p;
            if (single) { if (p < n && is_digit(s[p])) ++p; }
            else while (p < n && is_digit(s[p])) ++p;
            out = s.substr(b, p - b);
            return p > b;
        };
        if (!ws(true) || !lit('[') || !digits(h.size, false) || !lit(']') || !ws(true)) continue;
        if (!lit('Q') || !digits(h.quality, true) || !lit('+') || !ws(true)) continue;
        if (!lit('D') || !digits(h.defense, true) || !lit('+') || !ws(true)) continue;
        if (!lit('|') || !ws(true) || !digits(h.points, false)) continue;
        ws(false);
        if (s.substr(p, 3) != "pts") continue;
        p += 3;
        if (!ws(true) || !lit('|') || !ws(true)) continue;
        h.name = strip(s.substr(0, i));
        h.rules = s.substr(p);
        return true;
    }
    return false;
}

struct Weapon {
    long long count = 1;
    long long range = 0;    // 0 = melee (None or 0 in the Python script)
    long long attacks = 0;
    long long ap = 0;       // 0 = no AP (None or AP(0))
    std::string specials;   // normalized, ';'-joined
};

// Parse a stats string like 'A3, AP(1), Rending'.
void parse_weapon_stats(std::string_view stats, Weapon& w, std::vector<std::string_view>& tmp) {
    std::vector<std::string_view> parts;
    split_top_level(stats, parts, true);
    std::vector<std::string_view> specials;
    for (auto part : parts) {
        if (part.empty()) continue;
        if (part.size() >= 2 && (part[0] == 'A' || part[0] == 'a')) {
            auto rest = part.substr(1);
            if (std::all_of(rest.begin(), rest.end(), is_digit)) { w.attacks = to_int(rest); continue; }
            if (rest.size() >= 4 && (rest[0] == 'P' || rest[0] == 'p') && rest[1] == '(' && rest.back() == ')') {
                auto num = rest.substr(2, rest.size() - 3);
                bool neg = !num.empty() && num[0] == '-';
                auto d = neg ? num.substr(1) : num;
                if (!d.empty() && std::all_of(d.begin(), d.end(), is_digit)) {
                    w.ap = neg ? -to_int(d) : to_int(d);
                    continue;
                }
            }
        }
        specials.push_back(part);
    }
    w.specials = normalize_rules(specials, ';');
    (void)tmp;
}

// (?:(\d+)x\s+)?(?:(\d+)"\s+)?(?P<name>[^(]+?)\s*\((?P<stats>.+)\)$, tried in
// the order the regex engine backtracks.
bool parse_weapon(std::string_view part, Weapon& w, std::vector<std::string_view>& tmp) {
    auto try_rest = [&](std::string_view rest) -> bool {
        // name: at least one non-'(' char, then \s*\( ... \)$ with .+ greedy
        size_t open = rest.find('(');
        if (open == std::string_view::npos || open == 0) return false;
        if (rest.find('\n') != std::string_view::npos) return false;
        if (rest.back() != ')' || rest.size() < open + 3) return false;
        parse_weapon_stats(rest.substr(open + 1, rest.size() - open - 2), w, tmp);
        return true;
    };
    auto count_prefix = [&](std::string_view s, size_t& after, long long& value) {
        size_t p = 0;
        while (p < s.size() && is_digit(s[p])) ++p;
        if (p == 0 || p >= s.size() || s[p] != 'x') return false;
        size_t q = p + 1;
        while (q < s.size() && is_space(static_cast<unsigned char>(s[q]))) ++q;
        if (q == p + 1) return false;
        value = to_int(s.substr(0, p));
        after = q;
        return true;
    };
    auto range_prefix = [&](std::string_view s, size_t& after, long long& value) {
        size_t p = 0;
        while (p < s.size() && is_digit(s[p])) ++p;
        if (p == 0 || p >= s.size() || s[p] != '"') return false;
        size_t q = p + 1;
        while (q < s.size() && is_space(static_cast<unsigned char>(s[q]))) ++q;
        if (q == p + 1) return false;
        value = to_int(s.substr(0, p));
        after = q;
        return true;
    };
    size_t a = 0;
    long long cnt = 0;
    bool has_count = count_prefix(part, a, cnt);
    for (int with_count = has_count ? 1 : 0; with_count >= 0; --with_count) {
        std::string_view s1 = with_count ? part.substr(a) : part;
        size_t b = 0;
        long long rng = 0;
        bool has_range = range_prefix(s1, b, rng);
        for (int with_range = has_range ? 1 : 0; with_range >= 0; --with_range) {
            std::string_view s2 = with_range ? s1.substr(b) : s1;
            w = Weapon{};
            if (try_rest(s2)) {
                w.count = with_count ? cnt : 1;
                w.range = with_range ? rng : 0;
                return true;
            }
        }
    }
    return false;
}

// "R=..|A=..|AP=..|S=..*count|..." for the weapons line
std::string weapons_key(std::string_view line) {
    line = strip(line);
    if (line.empty() || line == "-") return {};
    std::vector<std::string_view> parts, tmp;
    split_top_level(line, parts, true);
    std::vector<std::pair<std::string, long long>> counts;
    for (auto part : parts) {
        if (part.empty()) continue;
        Weapon w;
        if (!parse_weapon(part, w, tmp)) continue;
        std::string key = "R=" + std::to_string(w.range) + "|A=" + std::to_string(w.attacks) +
                          "|AP=" + (w.ap ? std::to_string(w.ap) : std::string("-")) + "|S=" + w.specials;
        auto it = std::find_if(counts.begin(), counts.end(), [&](auto& kv) { return kv.first == key; });
        if (it == counts.end()) counts.emplace_back(std::move(key), w.count);
        else it->second += w.count;
    }
    std::sort(counts.begin(), counts.end());
    std::string out;
    for (size_t i = 0; i < counts.size(); ++i) {
        if (i) out.push_back('|');
        out += counts[i].first;
        out.push_back('*');
        out += std::to_string(counts[i].second);
    }
    return out;
}

// =============================================================================
// Input sources
// =============================================================================

// Receives the loadout lines of each group (a faction, a file).
struct LineSink {
    virtual ~LineSink() = default;
    virtual void begin_group(const std::string& faction) = 0;
    virtual void line(std::string_view text) = 0;
    virtual void end_group() = 0;
};

class FileReader {
public:
    explicit FileReader(const fs::path& path) : f_(std::fopen(path.string().c_str(), "rb")), buf_(1 << 22) {
        if (!f_) throw std::runtime_error("cannot open " + path.string());
    }
    ~FileReader() { if (f_) std::fclose(f_); }
    int peek() { if (pos_ == len_ && !fill()) return EOF; return static_cast<unsigned char>(buf_[pos_]); }
    int get() { int c = peek(); if (c != EOF) ++pos_; return c; }
    // Append bytes up to (not including) the first '"' or '\\' in the buffer.
    void take_plain(std::string& s) {
        for (;;) {
            if (pos_ == len_ && !fill()) return;
            const char* b = buf_.data() + pos_;
            size_t avail = len_ - pos_, k = 0;
            while (k < avail && b[k] != '"' && b[k] != '\\') ++k;
            s.append(b, k);
            pos_ += k;
            if (k < avail) return;
        }
    }
private:
    bool fill() {
        len_ = std::fread(buf_.data(), 1, buf_.size(), f_);
        pos_ = 0;
        return len_ > 0;
    }
    FILE* f_;
    std::vector<char> buf_;
    size_t pos_ = 0, len_ = 0;
};

// Text file: one group, lines split like str.splitlines() (\n, \r\n, \r).
void read_text(const fs::path& path, const std::string& faction, LineSink& sink,
               const std::function<std::string(std::string_view)>& transform = nullptr) {
    FILE* f = std::fopen(path.string().c_str(), "rb");
    if (!f) throw std::runtime_error("cannot open " + path.string());
    sink.begin_group(faction);
    std::vector<char> buf(1 << 22);
    std::string carry;  // partial line from the previous block
    bool first = true, skip_lf = false;
    auto emit = [&](std::string_view v) {
        if (first && v.substr(0, 3) == "\xEF\xBB\xBF") v.remove_prefix(3);  // BOM
        first = false;
        if (transform) sink.line(transform(v));
        else sink.line(v);
    };
    size_t n;
    while ((n = std::fread(buf.data(), 1, buf.size(), f)) > 0) {
        size_t start = 0;
        if (skip_lf && buf[0] == '\n') start = 1;
        skip_lf = false;
        for (size_t i = start; i < n; ++i) {
            char c = buf[i];
            if (c != '\n' && c != '\r') continue;
            if (carry.empty()) emit(std::string_view(buf.data() + start, i - start));
            else { carry.append(buf.data() + start, i - start); emit(carry); carry.clear(); }
            if (c == '\r') {
                if (i + 1 < n) { if (buf[i + 1] == '\n') ++i; }
                else skip_lf = true;
            }
            start = i + 1;
        }
        carry.append(buf.data() + start, n - start);
    }
    std::fclose(f);
    if (!carry.empty()) emit(carry);
    sink.end_group();
}

// Streaming reader for the merged-factions JSON layout. Only "factions"[i]
// "name"/"units" (or a top-level "units" list) are kept; everything else is
// skipped without being stored.
class JsonStream {
public:
    explicit JsonStream(const fs::path& path) : r_(path), path_(path.string()) {}

    // Returns true if the file had a "factions" list.
    bool run(LineSink& sink) {
        skip_bom();
        ws();
        expect('{');
        bool factions = false;
        if (!try_close('}')) {
            do {
                std::string key = string();
                ws(); expect(':');
                if (key == "factions") { factions = true; read_factions(sink); }
                else if (key == "units" && !factions) {
                    ws();
                    if (r_.peek() == '[') {
                        sink.begin_group("");
                        read_units(sink, nullptr);
                        sink.end_group();
                    } else skip_value();
                } else skip_value();
            } while (next_member('}'));
        }
        return factions;
    }

private:
    void read_factions(LineSink& sink) {
        ws(); expect('[');
        if (try_close(']')) return;
        do {
            ws(); expect('{');
            std::string name;
            bool have_name = false, did_units = false;
            std::vector<std::string> early;  // units seen before "name"
            if (!try_close('}')) {
                do {
                    std::string key = string();
                    ws(); expect(':');
                    if (key == "name") {
                        ws();
                        if (r_.peek() == '"') { name = string(); have_name = true; }
                        else skip_value();
                    } else if (key == "units") {
                        ws();
                        if (r_.peek() != '[') { skip_value(); continue; }
                        if (have_name) {
                            sink.begin_group(name);
                            read_units(sink, nullptr);
                            sink.end_group();
                            did_units = true;
                        } else {
                            read_units(sink, &early);
                        }
                    } else skip_value();
                } while (next_member('}'));
            }
            if (!did_units) {
                sink.begin_group(name);
                for (auto& l : early) sink.line(l);
                sink.end_group();
            }
        } while (next_member(']'));
    }

    void read_units(LineSink& sink, std::vector<std::string>* buffer) {
        expect('[');
        if (try_close(']')) return;
        std::string s;
        do {
            ws();
            if (r_.peek() == '"') {
                string_into(s);
                if (buffer) buffer->push_back(s);
                else sink.line(s);
            } else skip_value();
        } while (next_member(']'));
    }

    [[noreturn]] void fail(const std::string& what) {
        throw std::runtime_error(path_ + ": JSON " + what);
    }
    void skip_bom() {
        if (r_.peek() == 0xEF) { r_.get(); r_.get(); r_.get(); }
    }
    void ws() {
        int c;
        while ((c = r_.peek()) == ' ' || c == '\n' || c == '\r' || c == '\t') r_.get();
    }
    void expect(char c) {
        ws();
        if (r_.get() != c) fail(std::string("expected '") + c + "'");
    }
    bool try_close(char c) {
        ws();
        if (r_.peek() == c) { r_.get(); return true; }
        return false;
    }
    bool next_member(char close) {
        ws();
        int c = r_.get();
        if (c == ',') return true;
        if (c == close) return false;
        fail(std::string("expected ',' or '") + close + "'");
    }
    std::string string() { std::string s; string_into(s); return s; }
    void string_into(std::string& s) {
        s.clear();
        ws();
        if (r_.get() != '"') fail("expected a string");
        for (;;) {
            r_.take_plain(s);
            int c = r_.get();
            if (c == EOF) fail("unterminated string");
            if (c == '"') return;
            if (c != '\\') { s.push_back(static_cast<char>(c)); continue; }
            c = r_.get();
            switch (c) {
                case '"': s.push_back('"'); break;
                case '\\': s.push_back('\\'); break;
                case '/': s.push_back('/'); break;
                case 'b': s.push_back('\b'); break;
                case 'f': s.push_back('\f'); break;
                case 'n': s.push_back('\n'); break;
                case 'r': s.push_back('\r'); break;
                case 't': s.push_back('\t'); break;
                case 'u': {
                    uint32_t cp = hex4();
                    if (cp >= 0xD800 && cp < 0xDC00) {
                        if (r_.get() != '\\' || r_.get() != 'u') fail("bad surrogate pair");
                        uint32_t lo = hex4();
                        cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                    }
                    append_utf8(s, cp);
                    break;
                }
                default: fail("bad escape");
            }
        }
    }
    uint32_t hex4() {
        uint32_t v = 0;
        for (int i = 0; i < 4; ++i) {
            int c = r_.get();
            v <<= 4;
            if (c >= '0' && c <= '9') v |= c - '0';
            else if (c >= 'a' && c <= 'f') v |= c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') v |= c - 'A' + 10;
            else fail("bad \\u escape");
        }
        return v;
    }
    static void append_utf8(std::string& s, uint32_t cp) {
        if (cp < 0x80) s.push_back(char(cp));
        else if (cp < 0x800) { s.push_back(char(0xC0 | (cp >> 6))); s.push_back(char(0x80 | (cp & 0x3F))); }
        else if (cp < 0x10000) {
            s.push_back(char(0xE0 | (cp >> 12))); s.push_back(char(0x80 | ((cp >> 6) & 0x3F)));
            s.push_back(char(0x80 | (cp & 0x3F)));
        } else {
            s.push_back(char(0xF0 | (cp >> 18))); s.push_back(char(0x80 | ((cp >> 12) & 0x3F)));
            s.push_back(char(0x80 | ((cp >> 6) & 0x3F))); s.push_back(char(0x80 | (cp & 0x3F)));
        }
    }
    void skip_value() {
        ws();
        int c = r_.peek();
        if (c == '"') { std::string tmp; string_into(tmp); return; }
        if (c == '{' || c == '[') {
            char close = c == '{' ? '}' : ']';
            r_.get();
            if (try_close(close)) return;
            do {
                if (close == '}') { string(); expect(':'); }
                skip_value();
            } while (next_member(close));
            return;
        }
        // number, true, false, null
        while ((c = r_.peek()) != EOF && c != ',' && c != '}' && c != ']' &&
               c != ' ' && c != '\n' && c != '\r' && c != '\t')
            r_.get();
    }

    FileReader r_;
    std::string path_;
};

// merge_all_factions.py: faction name from the parent folder name.
std::string faction_from_folder(const std::string& folder) {
    std::string name = folder;
    auto us = folder.rfind('_');
    if (us != std::string::npos) {
        std::string tail = folder.substr(us + 1);
        std::string digits;
        for (char c : tail) if (c != '.') digits.push_back(c);
        bool numeric = !digits.empty() && std::all_of(digits.begin(), digits.end(), is_digit);
        if (numeric || tail == "unknown") name = folder.substr(0, us);
    }
    std::replace(name.begin(), name.end(), '_', ' ');
    return name;
}

// merge_all_factions.py header pattern:
// ^(.+?)(\s*\[\d+\]\s+Q\d+\+\s+D\d+\+\s*\|.+)$  -> name [FID:x]rest
std::string tag_header(std::string_view s, const std::string& fid) {
    const size_t n = s.size();
    for (size_t i = 1; i < n; ++i) {
        size_t p = i;
        while (p < n && is_space(static_cast<unsigned char>(s[p]))) ++p;
        auto need = [&](char c) { if (p < n && s[p] == c) { ++p; return true; } return false; };
        auto digits = [&]() { size_t b = p; while (p < n && is_digit(s[p])) ++p; return p > b; };
        auto spaces = [&](bool one) {
            size_t b = p;
            while (p < n && is_space(static_cast<unsigned char>(s[p]))) ++p;
            return !one || p > b;
        };
        if (!need('[') || !digits() || !need(']') || !spaces(true)) continue;
        if (!need('Q') || !digits() || !need('+') || !spaces(true)) continue;
        if (!need('D') || !digits() || !need('+')) continue;
        spaces(false);
        if (!need('|') || p >= n) continue;
        std::string out(rstrip(s.substr(0, i)));
        out += " [FID:" + fid + "]";
        out += s.substr(i);
        return out;
    }
    return std::string(s);
}

struct InputSpec {
    enum Kind { Json, Text, Dir } kind = Text;
    fs::path path;
    std::vector<std::pair<fs::path, std::string>> dir_files;  // (file, faction)
};

class StripBlankEnds : public LineSink {
    // Drops leading/trailing blank lines of each group (merge_all_factions.py).
public:
    explicit StripBlankEnds(LineSink& next) : next_(next) {}
    void begin_group(const std::string& f) override { next_.begin_group(f); started_ = false; blanks_.clear(); }
    void line(std::string_view t) override {
        if (strip(t).empty()) { if (started_) blanks_.emplace_back(t); return; }
        for (auto& b : blanks_) next_.line(b);
        blanks_.clear();
        started_ = true;
        next_.line(t);
    }
    void end_group() override { next_.end_group(); }
private:
    LineSink& next_;
    bool started_ = false;
    std::vector<std::string> blanks_;
};

bool read_input(const InputSpec& in, LineSink& sink) {
    if (in.kind == InputSpec::Json) {
        JsonStream js(in.path);
        return js.run(sink);
    }
    if (in.kind == InputSpec::Text) {
        read_text(in.path, "", sink);
        return false;
    }
    for (auto& [file, faction] : in.dir_files) {
        std::string fid = hex8(Sha1::tag(faction));
        StripBlankEnds strip_ends(sink);
        read_text(file, faction, strip_ends, [&](std::string_view l) { return tag_header(l, fid); });
    }
    return true;
}

// =============================================================================
// Reduction
// =============================================================================

struct Options {
    bool merge_units = false;      // drop the unit name from the key
    bool merge_identical = false;  // also drop the faction (casters keep it)
};

// Pairs header and weapons lines per group, like parse_lines().
class LoadoutReader : public LineSink {
public:
    using Handler = std::function<void(const std::string& faction, std::string_view header_line,
                                       const Header& h, std::string_view weapons_line)>;
    explicit LoadoutReader(Handler h) : handler_(std::move(h)) {}
    void begin_group(const std::string& f) override { faction_ = f; pending_ = false; }
    void line(std::string_view text) override {
        if (pending_) {
            emit(strip(text));
            return;
        }
        auto s = strip(text);
        if (!s.empty() && match_header(s, header_)) {
            header_line_.assign(s);
            match_header(header_line_, header_);  // views into our copy
            pending_ = true;
        }
    }
    void end_group() override {
        if (pending_) emit({});
    }
private:
    void emit(std::string_view weapons) {
        pending_ = false;
        handler_(faction_, header_line_, header_, weapons);
    }
    Handler handler_;
    std::string faction_;
    std::string header_line_;
    Header header_{};
    bool pending_ = false;
};

struct Digest128 {
    uint64_t a, b;
    bool operator==(const Digest128& o) const { return a == o.a && b == o.b; }
};
struct DigestHash {
    size_t operator()(const Digest128& d) const { return static_cast<size_t>(d.a ^ (d.b * 0x9E3779B97F4A7C15ULL)); }
};

// Open-addressing table: 128-bit key digest -> bucket id.
class BucketTable {
public:
    BucketTable() { resize(1 << 20); }
    // Returns {id, inserted}.
    std::pair<uint32_t, bool> find_or_insert(const Digest128& d, uint32_t next_id) {
        if ((used_ + 1) * 10 > slots_.size() * 7) resize(slots_.size() * 2);
        size_t mask = slots_.size() - 1;
        size_t i = DigestHash{}(d) & mask;
        for (;;) {
            Slot& s = slots_[i];
            if (s.id == kEmpty) { s.d = d; s.id = next_id; ++used_; return {next_id, true}; }
            if (s.d == d) return {s.id, false};
            i = (i + 1) & mask;
        }
    }
private:
    static constexpr uint32_t kEmpty = 0xFFFFFFFFu;
    struct Slot { Digest128 d{0, 0}; uint32_t id = kEmpty; };
    void resize(size_t n) {
        std::vector<Slot> old;
        old.swap(slots_);
        slots_.assign(n, Slot{});
        used_ = 0;
        size_t mask = n - 1;
        for (auto& s : old) {
            if (s.id == kEmpty) continue;
            size_t i = DigestHash{}(s.d) & mask;
            while (slots_[i].id != kEmpty) i = (i + 1) & mask;
            slots_[i] = s;
            ++used_;
        }
    }
    std::vector<Slot> slots_;
    size_t used_ = 0;
};

// Set of 32-bit [BKT:] tags already handed out.
class TagSet {
public:
    TagSet() : slots_(1 << 20, 0), used_(0) {}
    bool insert(uint32_t tag) {  // false if present
        uint64_t v = uint64_t(tag) + 1;  // 0 = empty
        if ((used_ + 1) * 10 > slots_.size() * 7) grow();
        size_t mask = slots_.size() - 1;
        size_t i = (v * 0x9E3779B97F4A7C15ULL) >> 20 & mask;
        while (slots_[i]) {
            if (slots_[i] == v) return false;
            i = (i + 1) & mask;
        }
        slots_[i] = v;
        ++used_;
        return true;
    }
private:
    void grow() {
        std::vector<uint64_t> old;
        old.swap(slots_);
        slots_.assign(old.size() * 2, 0);
        used_ = 0;
        for (auto v : old) if (v) insert(uint32_t(v - 1));
    }
    std::vector<uint64_t> slots_;
    size_t used_;
};

struct Bucket {
    uint64_t rep = 0;          // loadout ordinal of the representative
    int64_t rep_points = 0;
    int64_t min_points = 0, max_points = 0;
    uint32_t count = 0;
    uint32_t tag = 0;
    uint32_t rep_text = 0;     // index into rep sort strings
};

// Python string comparison for the tie-break (code point order = UTF-8 byte order).
struct Reducer {
    Options opt;
    BucketTable table;
    TagSet tags;
    std::vector<Bucket> buckets;
    std::vector<uint32_t> bucket_of;     // per loadout
    std::vector<std::string> rep_sort;   // tie-break text of each bucket's representative
    std::vector<std::string> factions;   // faction names in first-seen order
    std::unordered_map<std::string, uint32_t> faction_index;
    std::vector<uint32_t> faction_last_group;
    uint32_t group_counter = 0;
    uint64_t ordinal = 0;

    // Key that is equal only for loadouts the simulator plays identically.
    std::string key_for(const std::string& faction, const Header& h, std::string_view weapons,
                        const std::vector<std::string_view>& rules) const {
        std::string who;
        bool keep_faction = !opt.merge_identical || has_caster_rule(rules);
        if (keep_faction) who = faction.empty() ? find_tag(h.name, "FID:", true) : faction;
        if (!opt.merge_units && !opt.merge_identical) who += "|" + base_name(h.name);
        std::string key = who;
        key += "||Q"; key += h.quality; key += "+|D"; key += h.defense;
        key += "+|S="; key += std::to_string(to_int(h.size));
        key += "||RULES=";
        key += normalize_rules(rules, ',');
        key += "||W=";
        key += weapons_key(weapons);
        return key;
    }

    // Representative = min (points, faction, unit name, full name). With the
    // default scope faction and unit are the same for every member, so the
    // full name alone gives the same order and costs less memory.
    std::string sort_text(const std::string& faction, const Header& h) const {
        if (!opt.merge_identical && !opt.merge_units) return std::string(h.name);
        return faction + '\x01' + base_name(h.name) + '\x01' + std::string(h.name);
    }

    void note_group(const std::string& faction) {
        auto [it, inserted] = faction_index.emplace(faction, uint32_t(factions.size()));
        if (inserted) { factions.push_back(faction); faction_last_group.push_back(0); }
        faction_last_group[it->second] = group_counter++;
    }

    void add(const std::string& faction, const Header& h, std::string_view weapons) {
        std::vector<std::string_view> rules;
        auto rs = h.rules;
        if (!rs.empty() && strip(rs) != "-") split_top_level(rs, rules, false);
        std::string key = key_for(faction, h, weapons, rules);
        auto dg = Sha1::digest(key);
        Digest128 d{0, 0};
        std::memcpy(&d.a, dg.data(), 8);
        std::memcpy(&d.b, dg.data() + 8, 8);
        uint32_t next = static_cast<uint32_t>(buckets.size());
        auto [id, inserted] = table.find_or_insert(d, next);
        int64_t pts = to_int(h.points);
        if (inserted) {
            Bucket b;
            b.rep = ordinal;
            b.rep_points = b.min_points = b.max_points = pts;
            b.count = 1;
            // [BKT:] = sha1(key)[:8], re-salted on a collision (same order as Python)
            uint32_t tag = (uint32_t(dg[0]) << 24) | (uint32_t(dg[1]) << 16) | (uint32_t(dg[2]) << 8) | dg[3];
            for (int salt = 1; !tags.insert(tag); ++salt)
                tag = Sha1::tag(key + "#" + std::to_string(salt));
            b.tag = tag;
            b.rep_text = static_cast<uint32_t>(rep_sort.size());
            rep_sort.push_back(sort_text(faction, h));
            buckets.push_back(b);
        } else {
            Bucket& b = buckets[id];
            ++b.count;
            b.min_points = std::min(b.min_points, pts);
            b.max_points = std::max(b.max_points, pts);
            if (pts <= b.rep_points) {
                std::string st = sort_text(faction, h);
                if (pts < b.rep_points || st < rep_sort[b.rep_text]) {
                    b.rep = ordinal;
                    b.rep_points = pts;
                    rep_sort[b.rep_text] = std::move(st);
                }
            }
        }
        bucket_of.push_back(id);
        ++ordinal;
    }
};

class Pass1 : public LineSink {
public:
    explicit Pass1(Reducer& r)
        : r_(r), reader_([this](const std::string& f, std::string_view, const Header& h, std::string_view w) {
              r_.add(f, h, w);
          }) {}
    void begin_group(const std::string& f) override { r_.note_group(f); reader_.begin_group(f); }
    void line(std::string_view t) override { reader_.line(t); }
    void end_group() override { reader_.end_group(); }
private:
    Reducer& r_;
    LoadoutReader reader_;
};

// Buffered writer
class Out {
public:
    explicit Out(const fs::path& p) : f_(std::fopen(p.string().c_str(), "wb")) {
        if (!f_) throw std::runtime_error("cannot write " + p.string());
        buf_.reserve(1 << 22);
    }
    ~Out() { close(); }
    void write(std::string_view s) {
        buf_.append(s);
        if (buf_.size() >= (1 << 22)) flush();
    }
    void close() {
        if (!f_) return;
        flush();
        std::fclose(f_);
        f_ = nullptr;
    }
private:
    void flush() {
        if (!buf_.empty() && std::fwrite(buf_.data(), 1, buf_.size(), f_) != buf_.size())
            throw std::runtime_error("write failed (disk full?)");
        buf_.clear();
    }
    FILE* f_;
    std::string buf_;
};

// json.dumps(s, ensure_ascii=False)
void json_string(std::string& out, std::string_view s) {
    out.push_back('"');
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\u%04x", c);
                    out += buf;
                } else out.push_back(static_cast<char>(c));
        }
    }
    out.push_back('"');
}

// Writes representatives (in bucket order per faction) and the member list.
class Pass2 : public LineSink {
public:
    Pass2(Reducer& r, Out& out, bool json_out, bool txt_from_factions, const std::string& single_name,
          Out* members)
        : r_(r), out_(out), json_out_(json_out), single_name_(single_name), members_(members),
          reader_([this](const std::string& f, std::string_view, const Header& h, std::string_view w) {
              handle(f, h, w);
          }) {
        (void)txt_from_factions;
        pending_.resize(r.factions.size());
        if (json_out_) out_.write("{\n  \"factions\": [");
        if (members_) members_->write("bkt\trep\tfaction\tfaction_id\tunit\tuid\tpoints\n");
    }

    void begin_group(const std::string& f) override {
        current_faction_ = r_.faction_index.at(f);
        reader_.begin_group(f);
    }
    void line(std::string_view t) override { reader_.line(t); }
    void end_group() override {
        reader_.end_group();
        if (r_.faction_last_group[current_faction_] == group_counter_++) flush_faction(current_faction_);
    }

    void finish() {
        if (json_out_) {
            if (single_json_open_) {
                out_.write("\n      ]\n    }");
            }
            out_.write(wrote_faction_ ? "\n  ]\n}\n" : "]\n}\n");
        } else {
            // text output: lines joined by \n, then rstrip + \n
            out_.write("\n");
        }
    }

private:
    void handle(const std::string& faction, const Header& h, std::string_view weapons) {
        uint64_t k = ordinal_++;
        uint32_t id = r_.bucket_of[k];
        const Bucket& b = r_.buckets[id];
        bool is_rep = b.rep == k;
        std::string name_base = base_name(h.name);
        std::string fid = find_tag(h.name, "FID:", true);
        if (members_) {
            std::string row = hex8(b.tag);
            row += is_rep ? "\t1\t" : "\t0\t";
            row += clean(faction); row += '\t'; row += fid; row += '\t';
            row += clean(name_base); row += '\t';
            row += find_tag(h.name, "UID:", false); row += '\t';
            row += std::to_string(to_int(h.points)); row += '\n';
            members_->write(row);
        }
        if (!is_rep) return;
        std::vector<std::string_view> rules;
        if (!h.rules.empty() && strip(h.rules) != "-") split_top_level(h.rules, rules, false);
        std::string header = name_base;
        if (!fid.empty()) header += " [FID:" + fid + "]";
        header += " [BKT:" + hex8(b.tag) + "] [" + std::to_string(to_int(h.size)) + "] Q";
        header += std::to_string(to_int(h.quality)) + "+ D" + std::to_string(to_int(h.defense)) + "+ | ";
        header += std::to_string(to_int(h.points)) + "pts | ";
        if (rules.empty()) header += "-";
        for (size_t i = 0; i < rules.size(); ++i) {
            if (i) header += ", ";
            header += rules[i];
        }
        std::string w = weapons.empty() ? std::string("-") : std::string(weapons);
        pending_[current_faction_].push_back({id, std::move(header), std::move(w)});
    }

    static std::string clean(std::string s) {
        for (auto& c : s) if (c == '\t' || c == '\n') c = ' ';
        return s;
    }

    void flush_faction(uint32_t fi) {
        auto& v = pending_[fi];
        if (v.empty()) return;
        std::sort(v.begin(), v.end(), [](const Rep& a, const Rep& b) { return a.id < b.id; });
        std::string buf;
        if (json_out_) {
            if (!single_name_.empty()) {
                // Input without faction names: one faction named after the file.
                if (!single_json_open_) {
                    buf += "\n    {\n      \"name\": ";
                    json_string(buf, single_name_);
                    buf += ",\n      \"faction_id\": ";
                    json_string(buf, find_tag(v.front().header, "FID:", false));
                    buf += ",\n      \"units\": [";
                    single_json_open_ = true;
                    wrote_faction_ = true;
                }
                for (auto& rep : v) {
                    for (const std::string* l : std::initializer_list<const std::string*>{&rep.header, &rep.weapons, &kEmpty}) {
                        buf += first_unit_line_ ? "\n        " : ",\n        ";
                        first_unit_line_ = false;
                        json_string(buf, *l);
                    }
                }
            } else {
                buf += wrote_faction_ ? ",\n    {\n      \"name\": " : "\n    {\n      \"name\": ";
                wrote_faction_ = true;
                json_string(buf, r_.factions[fi]);
                buf += ",\n      \"faction_id\": ";
                std::string fid;
                for (auto& rep : v) { fid = find_tag(rep.header, "FID:", false); if (!fid.empty()) break; }
                json_string(buf, fid);
                buf += ",\n      \"units\": [";
                bool first = true;
                for (auto& rep : v) {
                    for (const std::string* l : std::initializer_list<const std::string*>{&rep.header, &rep.weapons, &kEmpty}) {
                        buf += first ? "\n        " : ",\n        ";
                        first = false;
                        json_string(buf, *l);
                    }
                    if (buf.size() > (1 << 22)) { out_.write(buf); buf.clear(); }
                }
                buf += "\n      ]\n    }";
            }
        } else {
            for (auto& rep : v) {
                // The last blank line is dropped by the final rstrip.
                if (wrote_text_) buf += "\n\n";
                buf += rep.header; buf += '\n'; buf += rep.weapons;
                wrote_text_ = true;
                if (buf.size() > (1 << 22)) { out_.write(buf); buf.clear(); }
            }
        }
        out_.write(buf);
        v.clear();
        v.shrink_to_fit();
    }

    struct Rep { uint32_t id; std::string header, weapons; };
    inline static const std::string kEmpty;
    Reducer& r_;
    Out& out_;
    bool json_out_;
    std::string single_name_;
    Out* members_;
    LoadoutReader reader_;
    std::vector<std::vector<Rep>> pending_;
    uint32_t current_faction_ = 0;
    uint32_t group_counter_ = 0;
    uint64_t ordinal_ = 0;
    bool wrote_faction_ = false, wrote_text_ = false, single_json_open_ = false, first_unit_line_ = true;
};

// Guess the input kind and fail early on JSON-quoted text (old reducer bug).
InputSpec detect_input(const fs::path& p) {
    InputSpec in;
    in.path = p;
    if (fs::is_directory(p)) {
        in.kind = InputSpec::Dir;
        std::vector<fs::path> files;
        for (auto& sub : fs::directory_iterator(p)) {
            if (!sub.is_directory()) continue;
            for (auto& f : fs::directory_iterator(sub.path())) {
                std::string n = f.path().filename().string();
                if (f.is_regular_file() && n.size() > 17 && n.substr(n.size() - 17) == ".final.merged.txt")
                    files.push_back(f.path());
            }
        }
        // sorted by stem, case-insensitive (merge_all_factions.py)
        auto lower_stem = [](const fs::path& f) {
            std::string s = f.stem().string();
            for (auto& c : s) c = lower(c);
            return s;
        };
        std::stable_sort(files.begin(), files.end(),
                         [&](const fs::path& a, const fs::path& b) { return lower_stem(a) < lower_stem(b); });
        for (auto& f : files) {
            // Skip files with no non-blank line, like merge_all_factions.py
            FileReader r(f);
            bool content = false;
            for (int c; (c = r.get()) != EOF;)
                if (!is_space(static_cast<unsigned char>(c)) && c != 0xEF && c != 0xBB && c != 0xBF) { content = true; break; }
            if (!content) { std::cout << "  Skipping empty file: " << f.filename().string() << "\n"; continue; }
            in.dir_files.emplace_back(f, faction_from_folder(f.parent_path().filename().string()));
        }
        if (in.dir_files.empty()) throw std::runtime_error("no */*.final.merged.txt files in " + p.string());
        return in;
    }
    FileReader r(p);
    if (r.peek() == 0xEF) { r.get(); r.get(); r.get(); }
    int c;
    while ((c = r.peek()) != EOF && is_space(static_cast<unsigned char>(c))) r.get();
    if (c == '{') { in.kind = InputSpec::Json; return in; }
    in.kind = InputSpec::Text;
    // Python: any of the first 50 lines starting with '"' -> refuse
    FileReader r2(p);
    std::string line;
    int lines = 0;
    auto check = [&]() {
        auto s = std::string_view(line);
        size_t i = 0;
        while (i < s.size() && is_space(static_cast<unsigned char>(s[i]))) ++i;
        if (i < s.size() && s[i] == '"')
            throw std::runtime_error(p.string() + " holds JSON-quoted lines: it was made by reading a "
                                     "JSON file as text (old reducer bug). Run the reducer on "
                                     "all_factions_merged.json instead.");
        line.clear();
        ++lines;
    };
    while (lines < 50 && (c = r2.get()) != EOF) {
        if (c == '\n') check();
        else line.push_back(static_cast<char>(c));
    }
    if (lines < 50 && !line.empty()) check();
    return in;
}

void usage(const char* prog) {
    std::cout <<
        "reduce_loadouts - merge loadouts the simulator plays identically\n"
        "(C++ version of docs/reduce_loadouts_by_bucket.py: same buckets, tags and output)\n\n"
        "Usage: " << prog << " <input> [options]\n\n"
        "Input:\n"
        "  all_factions_merged.json   from merge_all_factions.py\n"
        "  a .txt loadout file        e.g. faction.final.merged.txt\n"
        "  an opr_pipeline output dir its */*.final.merged.txt are read and tagged with\n"
        "                             [FID:] like merge_all_factions.py (no need to merge)\n\n"
        "Options:\n"
        "  -o, --output <file>  Output file (default: <input>.reduced.json for merged\n"
        "                       factions or a folder, else <input>.reduced.txt)\n"
        "  --merge-units        Also merge identical loadouts of different units in a faction\n"
        "  --merge-identical    Merge identical loadouts across units and factions\n"
        "                       (casters stay split by faction for their spells)\n"
        "  --no-members         Don't write <output>.members.tsv\n"
        "  -h, --help           Show this help\n\n"
        "Writes <output>.members.tsv: one row per original loadout (bkt, rep, faction,\n"
        "faction_id, unit, uid, points) so results can be given back to every loadout.\n";
}

}  // namespace

int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    fs::path input, output;
    Options opt;
    bool members = true;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "-h" || a == "--help") { usage(argv[0]); return 0; }
        else if ((a == "-o" || a == "--output") && i + 1 < argc) output = argv[++i];
        else if (a == "--merge-units") opt.merge_units = true;
        else if (a == "--merge-identical") opt.merge_identical = true;
        else if (a == "--no-members") members = false;
        else if (!a.empty() && a[0] == '-') { std::cerr << "Unknown option: " << a << "\n"; usage(argv[0]); return 2; }
        else if (input.empty()) input = a;
        else { std::cerr << "Unexpected argument: " << a << "\n"; return 2; }
    }
    if (input.empty()) { usage(argv[0]); return 2; }
    if (opt.merge_units && opt.merge_identical) {
        std::cerr << "Error: --merge-units and --merge-identical can't be used together\n";
        return 2;
    }
    if (!fs::exists(input)) { std::cerr << "Error: Input file not found: " << input.string() << "\n"; return 1; }

    try {
        auto t0 = std::chrono::steady_clock::now();
        InputSpec in = detect_input(input);
        if (output.empty()) {
            if (in.kind == InputSpec::Dir) {
                output = input / "all_factions_merged.reduced.json";
            } else {
                std::string stem = input.stem().string();
                for (std::string pat : {".final.merged", ".final"}) {
                    for (size_t p; (p = stem.find(pat)) != std::string::npos;) stem.erase(p, pat.size());
                }
                // .json only if the head names "factions"
                FileReader r(input);
                std::string head;
                for (int c, k = 0; k < 4096 && (c = r.get()) != EOF; ++k) head.push_back(char(c));
                auto hs = strip(head);
                if (hs.substr(0, 3) == "\xEF\xBB\xBF") hs.remove_prefix(3);
                bool js = !hs.empty() && hs[0] == '{' && head.find("\"factions\"") != std::string::npos;
                output = input.parent_path() / (stem + ".reduced" + (js ? ".json" : ".txt"));
            }
        }
        std::string ext = output.extension().string();
        for (auto& c : ext) c = lower(c);
        bool json_out = ext == ".json";

        std::cout << "Reading loadouts from: " << input.string() << "\n";
        Reducer red;
        red.opt = opt;
        Pass1 p1(red);
        bool is_factions = read_input(in, p1);
        std::cout << "  Parsed " << red.ordinal << " loadouts ("
                  << std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count()
                  << " s)\n";
        if (red.ordinal == 0) {
            std::cout << "  No loadouts found!\n";
            return 0;
        }
        std::cout << "\nBucketing loadouts by effective rules...\n";
        if (opt.merge_identical) std::cout << "  (merging across units and factions; casters stay per faction)\n";
        else if (opt.merge_units) std::cout << "  (merging across units within each faction)\n";
        std::cout << "  Created " << red.buckets.size() << " buckets from " << red.ordinal << " loadouts\n";

        std::string single_name;
        if (json_out && !is_factions) {
            std::cout << "  Note: input has no faction names; writing one faction named after the file.\n";
            std::string fn = input.filename().string();
            single_name = fn.substr(0, fn.find('.'));
            if (input.stem().string().empty()) single_name = fn;
        }
        if (!json_out && is_factions)
            std::cout << "  Note: a .txt output loses faction names: casters then get no spells and "
                         "results are labelled with the file name. Use a .json output to keep them.\n";

        {
            Out out(output);
            std::unique_ptr<Out> mem;
            fs::path members_path = output;
            members_path += ".members.tsv";
            if (members) mem = std::make_unique<Out>(members_path);
            Pass2 p2(red, out, json_out, is_factions, single_name, mem.get());
            read_input(in, p2);
            p2.finish();
            out.close();
            if (mem) {
                mem->close();
                std::cout << "Wrote member list to: " << members_path.string() << "\n";
            }
        }
        std::cout << "\nWrote " << red.buckets.size() << " bucketed loadouts to: " << output.string() << "\n";

        double pct = (1.0 - double(red.buckets.size()) / double(red.ordinal)) * 100.0;
        char line[128];
        std::cout << "\n" << std::string(60, '=') << "\nREDUCTION STATISTICS\n" << std::string(60, '=') << "\n";
        auto commas = [](uint64_t v) {
            std::string s = std::to_string(v);
            for (int i = int(s.size()) - 3; i > 0; i -= 3) s.insert(size_t(i), ",");
            return s;
        };
        std::cout << "  Original loadouts:  " << commas(red.ordinal) << "\n";
        std::cout << "  Bucketed loadouts:  " << commas(red.buckets.size()) << "\n";
        std::snprintf(line, sizeof line, "  Reduction:          %.1f%%\n", pct);
        std::cout << line;

        std::vector<uint32_t> order(red.buckets.size());
        for (uint32_t i = 0; i < order.size(); ++i) order[i] = i;
        size_t top = std::min<size_t>(10, order.size());
        std::partial_sort(order.begin(), order.begin() + top, order.end(), [&](uint32_t a, uint32_t b) {
            if (red.buckets[a].count != red.buckets[b].count) return red.buckets[a].count > red.buckets[b].count;
            return a < b;
        });
        std::cout << "\nLargest buckets (most loadouts grouped together):\n" << std::string(60, '-') << "\n";
        for (size_t i = 0; i < top; ++i) {
            const Bucket& b = red.buckets[order[i]];
            std::string pts = b.min_points == b.max_points
                ? std::to_string(b.min_points) + "pts"
                : std::to_string(b.min_points) + "-" + std::to_string(b.max_points) + "pts";
            std::cout << "  [BKT:" << hex8(b.tag) << "]: " << b.count << " loadouts, " << pts << "\n";
        }
        double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        std::snprintf(line, sizeof line, "\nDone in %.1f s\n", secs);
        std::cout << line;
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
    return 0;
}
