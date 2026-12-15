// One-pass timestamp and YUV frame verification for Apple silicon.
// Compile against the local Homebrew FFmpeg headers. No hardware pixel conversion.
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/error.h>
}
#include <CommonCrypto/CommonDigest.h>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>

namespace {
void check(bool ok, const char *why) {
    if (!ok) {
        std::fprintf(stderr, "UHD decode: %s\n", why);
        std::exit(1);
    }
}

void write_frame(const AVFrame &frame) {
    bool subsampled = frame.format == AV_PIX_FMT_YUV420P;
    check((subsampled || frame.format == AV_PIX_FMT_YUV444P) && frame.width == 3840 && frame.height == 2160,
          "expected 3840x2160 yuv444p or yuv420p");
    check(frame.pts != AV_NOPTS_VALUE && frame.duration > 0, "missing timestamps");
    check(!frame.decode_error_flags && !(frame.flags & AV_FRAME_FLAG_CORRUPT), "damaged frame");
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    for (int plane = 0; plane < 3; ++plane) {
        const int width = frame.width >> (subsampled && plane != 0);
        const int height = frame.height >> (subsampled && plane != 0);
        // Hash the visible bytes in display order, excluding alignment padding.
        const auto *src = frame.data[plane];
        const int stride = frame.linesize[plane];
        check(src && (stride >= width || stride <= -width), "missing plane");
        if (stride == width) {
            CC_SHA256_Update(&ctx, src, width * height);
        } else {
            for (int row = 0; row < height; ++row)
                CC_SHA256_Update(&ctx, src + static_cast<ptrdiff_t>(row) * stride, width);
        }
    }
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &ctx);
    std::printf("%" PRId64 " %" PRId64 " %s ", frame.pts, frame.duration,
                subsampled ? "yuv420p" : "yuv444p");
    for (auto byte : digest) std::printf("%02x", unsigned(byte));
    std::putchar('\n');
}
} // namespace

int main(int argc, char **argv) {
    check(argc == 2 && argv[1][0] == '/', "expected one absolute file path");
    av_log_set_level(AV_LOG_ERROR);
    AVFormatContext *input = nullptr;
    AVDictionary *options = nullptr;
    av_dict_set(&options, "protocol_whitelist", "file", 0);
    auto *mov = av_find_input_format("mov");
    check(mov && avformat_open_input(&input, argv[1], mov, &options) >= 0, "cannot open MOV");
    av_dict_free(&options);
    check(avformat_find_stream_info(input, nullptr) >= 0 && input->nb_streams > 0, "no streams");
    const auto *stream = input->streams[0];
    const auto *params = stream->codecpar;
    check(params->codec_id == AV_CODEC_ID_H264 && params->width == 3840 && params->height == 2160,
          "expected UHD H.264 at stream zero");
    auto *decoder = avcodec_find_decoder(AV_CODEC_ID_H264);
    auto *context = avcodec_alloc_context3(decoder);
    check(decoder && context && avcodec_parameters_to_context(context, params) >= 0, "codec setup");
    context->pkt_timebase = stream->time_base;
    context->thread_count = 6;
    context->err_recognition = AV_EF_EXPLODE;
    check(avcodec_open2(context, decoder, nullptr) >= 0, "cannot open H.264 decoder");
    auto *packet = av_packet_alloc();
    auto *frame = av_frame_alloc();
    check(packet && frame, "allocation failed");
    auto decode = [&](const AVPacket *p) {
        check(avcodec_send_packet(context, p) >= 0, "bad packet");
        while (true) {
            const int state = avcodec_receive_frame(context, frame);
            if (state == (p ? AVERROR(EAGAIN) : AVERROR_EOF)) break;
            check(state >= 0, "decoder failed");
            write_frame(*frame);
            av_frame_unref(frame);
        }
    };
    int status;
    while ((status = av_read_frame(input, packet)) >= 0) {
        if (packet->stream_index == 0) decode(packet);
        av_packet_unref(packet);
    }
    check(status == AVERROR_EOF, "input read failed");
    decode(nullptr);
    av_frame_free(&frame);
    av_packet_free(&packet);
    avcodec_free_context(&context);
    avformat_close_input(&input);
    return std::fflush(stdout) == 0 ? 0 : 1;
}
