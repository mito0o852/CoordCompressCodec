// Adaptive binary range coder for DCC2. Reads a single block from stdin.
// The encoder and decoder share all prediction and integer update code.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using Byte = std::uint8_t;
using U32 = std::uint32_t;
using U64 = std::uint64_t;
using Bytes = std::vector<Byte>;

class Range {
    U32 low = 0, high = UINT32_MAX, code = 0;
    const Bytes &input;
    size_t pos = 0;

    Byte read() {
        if (pos >= input.size()) throw std::runtime_error("truncated range stream");
        return input[pos++];
    }

  public:
    const bool decoding;
    Bytes output;

    Range(const Bytes &source, bool decode) : input(source), decoding(decode) {
        if (decoding)
            for (int i = 0; i < 4; ++i)
                code = (code << 8) | read();
    }

    int bit(int probability, int value) {
        const U32 mid = low + U32((U64(high - low) * probability) >> 16);
        if (decoding) value = code <= mid;
        if (value)
            high = mid;
        else
            low = mid + 1;
        while ((low ^ high) < (1u << 24)) {
            if (decoding)
                code = (code << 8) | read();
            else
                output.push_back(Byte(low >> 24));
            low <<= 8;
            high = (high << 8) | 255;
        }
        return value;
    }

    void finish() {
        if (decoding) {
            if (code != low || pos != input.size())
                throw std::runtime_error("invalid range stream termination");
        } else {
            for (int i = 24; i >= 0; i -= 8)
                output.push_back(Byte(low >> i));
        }
    }
};

// Approximate log odds in units of 1/64. Build the inverse table with
// integer arithmetic so the bitstream does not depend on a platform libm.
struct Tables {
    std::array<int, 1537> sigmoid{};
    std::array<int, 256> logarithm{};

    Tables() {
        U64 odds = 1u << 24;
        for (int i = 0; i <= 768; ++i) {
            U64 den = odds + (1u << 24);
            int p = std::max(1, int(((U64(1) << 40) + den / 2) / den));
            sigmoid[768 - i] = p;
            sigmoid[768 + i] = 65536 - p;
            for (int n = 1; n <= 255; ++n)
                if (odds <= (U64(4 * n + 1) << 24)) logarithm[n] = i;
            odds += (odds + 32) / 64;
        }
    }
};

struct Counts {
    Byte n[2]{};
    void update(int bit) {
        if (n[bit] < 255) ++n[bit];
        Byte &other = n[1 - bit];
        if (other > 5) other = 4 + other / 4;
    }
};

// Each cached context has a 4-bit prefix tree. Eviction only loses statistics.
struct Slot {
    std::uint16_t tag = 0;
    Counts tree[15]{};
};

U32 mix(U32 x) {
    x ^= x >> 16;
    x *= 0x7feb352du;
    x ^= x >> 15;
    x *= 0x846ca68bu;
    return x ^ (x >> 16);
}

constexpr int contexts = 28;
constexpr int inputs = contexts + 4;
using Vec = std::array<int, inputs>;
using Keys = std::array<U32, contexts>;

struct Model {
    const Tables tables;
    std::vector<Slot> cache;
    std::vector<U32> positions;
    std::array<Vec, 384> weights{};
    // Context keys wrap modulo 2^32, including for long lines.
    U32 prevfield = 0, field = 0, first = 0, digitshape = 0;
    U32 word = 0, previous = 0, before = 0, shape = 0, digits = 0;
    U32 classes = 0, recent = 0, column = 0;
    size_t reference = 0, length = 0;
    Keys keys{};

    explicit Model(size_t size)
        : cache(1u << (size < 65536    ? 17
                       : size < 524288 ? 20
                                       : 22)),
          positions(1u << (size < 65536 ? 16 : 20)) {
        for (int i = 0; i < contexts; ++i)
            weights[0][i] = 1024;
        weights[0][contexts] = 8192;
    }

    void observe(Byte c) {
        bool digit = c >= '0' && c <= '9';
        bool letter = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c >= 128;
        if (letter)
            word = word * 263 + (c | 32);
        else if (word) {
            before = previous;
            previous = word;
            word = 0;
        }

        if (c == '\n') {
            first = 0;
            field = 0;
            prevfield = 0;
        } else if (c == ' ' || c == ',' || c == '\t') {
            prevfield = field;
            field = 0;
        } else {
            field = field * 263 + c;
            if (column == 0) first = field;
        }
        digitshape = (digitshape << 4) + (digit ? 0 : (c & 15));
        column = c == '\n' ? 0 : column + (c == ' ' || c == ',' || c == '\t');
        classes = (classes << 3) | (letter ? 1 : digit ? 2 : c == ' ' ? 3 : c == '\n' ? 4 : 5);
        shape = shape * 257 + (digit ? '0' : c);
        digits = digit ? digits + 1 : 0;
        recent = (recent << 8) | c;
    }

    // Use the last verified occurrence of a suffix as a copy prediction.
    // Only the reconstructed prefix is used, including for overlapping copies.
    void prepare(const Bytes &bytes, size_t pos) {
        static constexpr int orders[] = {0, 1, 2, 3, 4, 6, 9, 14, 24, 48};
        U32 h = 0;
        int n = 0;
        for (int i = 0; i < 10; ++i) {
            while (n < orders[i] && size_t(n) < pos) {
                ++n;
                h = h * 263 + bytes[pos - n] + 1;
            }
            keys[i] = h;
        }
        // Word prefixes, character classes and sparse byte histories.
        keys[10] = word;
        keys[11] = word + 37 * previous;
        keys[12] = word + 31 * previous + 337 * before;
        keys[13] = classes;
        keys[14] = ((classes & 0x7fff) << 8) + (recent & 255);
        keys[15] = recent & 0xff00;
        keys[16] = recent & 0xff00ff;
        keys[17] = (column << 16) + (recent & 65535);
        keys[18] = (shape & 0xffff) + (digits << 16);
        keys[19] = (recent & 255) + (digits << 8) + ((classes & 0x7fff) << 16);
        // Generic row/field contexts. No parsing assumptions affect decoding.
        keys[20] = column * 277 + field;
        keys[21] = (digitshape & 0xffffff) * 271 + (recent & 255);
        keys[22] = ((classes & 0x1ffff) << 8) + column;
        keys[23] = (recent & 65535) + 65536 * digits;
        keys[24] = first * 269 + column * 311 + field;
        keys[25] = prevfield * 271 + field;
        keys[26] = (recent & 65535) + first * 65536;
        keys[27] = (column << 16) + first + (recent & 255) * 311;
        for (int i = 0; i < contexts; ++i)
            keys[i] = mix(keys[i] ^ (0x9e3779b9u * (i + 1)));

        for (int order : {4, 7}) {
            auto &last = positions[keys[order] & (positions.size() - 1)];
            size_t p = last;
            last = U32(pos);
            if (length < 48 && p && p < pos) {
                size_t count = 0;
                while (count < p && count < 64 && bytes[pos - 1 - count] == bytes[p - 1 - count])
                    ++count;
                if (count >= 4 && count > length) {
                    length = count;
                    reference = p;
                }
            }
        }
    }

    int process(Range &range, const Bytes &bytes, size_t pos, int original) {
        prepare(bytes, pos);
        int expected = length ? bytes[reference] : 0;
        int match = length == 0   ? 0
                    : length < 8  ? 1
                    : length < 16 ? 2
                    : length < 32 ? 3
                    : length < 64 ? 4
                                  : 5;
        int prefix = 0;
        std::array<Slot *, contexts> slots;
        for (int b = 7; b >= 0; --b) {
            if (b == 7 || b == 3) {
                for (int i = 0; i < contexts; ++i) {
                    U32 key = b == 7 ? keys[i] : mix(keys[i] + prefix + 1);
                    auto &s = cache[key & (cache.size() - 1)];
                    auto tag = std::uint16_t(key >> 16);
                    if (s.tag != tag) {
                        s = Slot{};
                        s.tag = tag;
                    }
                    slots[i] = &s;
                }
            }
            int mask = 1 << (3 - (b & 3));
            int index = (prefix & (mask - 1)) + mask - 1;
            Vec x;
            int longest = 0;
            for (int i = 0; i < contexts; ++i) {
                auto &state = slots[i]->tree[index];
                x[i] = tables.logarithm[state.n[1]] - tables.logarithm[state.n[0]];
                if (i < 10 && (state.n[0] | state.n[1])) longest = i;
            }
            bool copying = length && (expected >> (b + 1)) == prefix;
            int vote = copying ? (((expected >> b) & 1) ? 1 : -1) : 0;
            x[contexts] = vote * (128 + 64 * match);
            x[contexts + 1] = x[longest];
            x[contexts + 2] = 64;
            x[contexts + 3] = vote * 128;
            // An extra vote only for a context that has seen a single bit value.
            if (slots[longest]->tree[index].n[0] && slots[longest]->tree[index].n[1])
                x[contexts + 1] = 0;

            // Adaptive logistic mixture. The selected weight vectors depend
            // exclusively on the prefix the decoder already knows.
            Vec *banks[] = {&weights[0],
                            &weights[1 + (recent & 255)],
                            &weights[257 + b],
                            &weights[265 + longest + (copying ? 10 : 0)],
                            &weights[285 + (column < 15 ? column : 15) + (copying ? 16 : 0)],
                            &weights[320 + ((classes & 63))]};
            std::int64_t score = 0;
            for (auto bank : banks)
                for (int i = 0; i < inputs; ++i)
                    score += x[i] * (*bank)[i];
            int p = tables.sigmoid[768 + std::clamp(int(score / 16384), -768, 768)];
            int bit = range.bit(p, (original >> b) & 1);
            int error = bit * 65536 - p;
            for (int i = 0; i < inputs; ++i) {
                int delta = (error * x[i]) / (3 * 65536);
                for (auto bank : banks)
                    (*bank)[i] = std::clamp((*bank)[i] + delta, -65536, 65536);
            }
            for (auto s : slots)
                s->tree[index].update(bit);
            prefix = (prefix << 1) | bit;
        }
        if (length && prefix == expected) {
            ++length;
            ++reference;
        } else
            length = 0;
        observe(Byte(prefix));
        return prefix;
    }
};
} // namespace

int main(int argc, char **argv) {
    try {
        std::ios::sync_with_stdio(false);
        if (argc != 3 || (std::string(argv[1]) != "encode" && std::string(argv[1]) != "decode"))
            throw std::runtime_error("usage: mix encode|decode original_size");
        bool decoding = std::string(argv[1]) == "decode";
        const auto size = std::stoull(argv[2]);
        if (size > (1u << 28)) throw std::runtime_error("block exceeds 256 MiB");
        Bytes input(std::istreambuf_iterator<char>(std::cin), {});
        if (!decoding && input.size() != size) throw std::runtime_error("size mismatch");
        Range range(input, decoding);
        Model model(size);
        Bytes restored(decoding ? size : 0);
        const Bytes &history = decoding ? restored : input;
        for (size_t i = 0; i < size; ++i) {
            int c = model.process(range, history, i, decoding ? 0 : input[i]);
            if (decoding) restored[i] = Byte(c);
        }
        range.finish();
        const Bytes &result = decoding ? restored : range.output;
        std::cout.write(reinterpret_cast<const char *>(result.data()), result.size());
        return std::cout ? 0 : 1;
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
