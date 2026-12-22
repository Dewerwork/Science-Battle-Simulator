#pragma once

// Streaming readers for loadout files, shared by reduce_loadouts and screen_sim.
// Lines go to a LineSink one at a time, so a file of millions of loadouts never
// has to fit in memory.

#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <functional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace loadouts {

namespace fs = std::filesystem;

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
inline void read_text(const fs::path& path, const std::string& faction, LineSink& sink,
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

} // namespace loadouts
