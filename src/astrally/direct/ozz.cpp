#include <ozz/animation/offline/animation_builder.h>
#include <ozz/animation/offline/raw_animation.h>
#include <ozz/animation/offline/raw_skeleton.h>
#include <ozz/animation/offline/skeleton_builder.h>
#include <ozz/animation/runtime/animation.h>
#include <ozz/animation/runtime/local_to_model_job.h>
#include <ozz/animation/runtime/sampling_job.h>
#include <ozz/animation/runtime/skeleton.h>
#include <ozz/base/maths/soa_transform.h>
#include <algorithm>
#include <cmath>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace {
using namespace ozz::animation;
using namespace ozz::math;
struct Player {
    ozz::unique_ptr<Skeleton> skeleton;
    ozz::unique_ptr<Animation> clip;
    SamplingJob::Context context;
    std::vector<SoaTransform> local;
    std::vector<Float4x4> model, inverseBind;
    std::vector<float> palette;
    Float3 center;
    float extent;

    void globals(ozz::span<const SoaTransform> pose) {
        LocalToModelJob job;
        job.skeleton = skeleton.get();
        job.input = pose;
        job.output = ozz::make_span(model);
        if (!job.Run()) throw std::runtime_error("ozz local-to-model failed");
    }

    Player() {
        std::ifstream in("tracks.txt");
        in.exceptions(std::ios::failbit | std::ios::badbit);
        offline::RawSkeleton raw;
        offline::RawAnimation anim;
        int count;
        in >> count >> anim.duration;
        anim.tracks.resize(count);
        std::vector<offline::RawSkeleton::Joint*> joints;
        auto read = [&](Transform &t) {
            auto &p = t.translation;
            auto &q = t.rotation;
            in >> p.x >> p.y >> p.z >> q.x >> q.y >> q.z >> q.w;
            q = Normalize(q);
        };
        for (int i=0; i<count; ++i) {
            int parent, keys;
            in >> parent >> keys;
            // Depth-first input only revisits ancestors still on the current branch.
            auto &children = parent < 0 ? raw.roots : joints.at(parent)->children;
            children.emplace_back();
            auto &joint = children.back();
            joints.push_back(&joint);
            read(joint.transform);
            auto &track = anim.tracks[i];
            for (int j=0; j<std::max(1,keys); ++j) {
                float time = 0;
                Transform t = joint.transform;
                if (keys) { in >> time; read(t); }
                track.translations.push_back({time,t.translation});
                track.rotations.push_back({time,t.rotation});
            }
        }
        in >> center.x >> center.y >> center.z >> extent;
        skeleton = offline::SkeletonBuilder{}(raw);
        clip = offline::AnimationBuilder{}(anim);
        if (!skeleton || !clip || !(extent>0)) throw std::runtime_error("invalid ozz rig or motion");
        context.Resize(count);
        local.resize(skeleton->num_soa_joints());
        model.resize(count);
        globals(skeleton->joint_rest_poses());
        for (auto &bind : model) inverseBind.push_back(Invert(bind));
        palette.resize(16*count);
    }

    void sample(double seconds) {
        SamplingJob job;
        job.animation = clip.get();
        job.context = &context;
        job.ratio = std::fmod(seconds,clip->duration())/clip->duration();
        job.output = ozz::make_span(local);
        if (!job.Run()) throw std::runtime_error("ozz sampling failed");
        globals(ozz::make_span(local));
        for (size_t i=0; i<model.size(); ++i) {
            auto m = model[i]*inverseBind[i];
            for (int c=0;c<4;++c) StorePtrU(m.cols[c],palette.data()+16*i+4*c);
        }
    }
};
Player& player() { static Player p; return p; }
}

const std::vector<float>& skinPalette() { return player().palette; }

void animate(float *u, int frame, int fps, int width, int height, bool) {
    auto &p = player();
    p.sample(double(frame)/fps);
    u[0] = -.6f; u[1] = .8f; u[2] = .75f; u[3] = .22f;
    u[4] = .06f;
    u[8] = p.center.x; u[9] = p.center.y; u[10] = p.center.z;
    u[11] = 1.6f/p.extent;
    u[12] = std::min(1.f,float(height)/width);
    u[13] = std::min(1.f,float(width)/height);
}
