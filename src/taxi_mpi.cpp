// g++ -O3 -std=c++17 src/taxi_mpi.cpp -lmsmpi -o build/taxi-mpi.exe
// Linux: mpic++ -O3 -std=c++17 src/taxi_mpi.cpp -o build/taxi-mpi
#include "taxi_common.hpp"
#include <mpi.h>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

using Wire = std::array<std::int64_t, 96>;
int rank_id = 0, ranks = 1;
void check(int code) {
    if (code != MPI_SUCCESS) {
        char message[MPI_MAX_ERROR_STRING]; int n;
        MPI_Error_string(code, message, &n);
        throw std::runtime_error(std::string(message, n));
    }
}
Wire pack(const Table& t) {
    Wire w{};
    for (int h=0; h<24; ++h) {
        w[4*h]=t[h].trips; w[4*h+1]=t[h].metered;
        w[4*h+2]=t[h].direct; w[4*h+3]=t[h].seconds;
    }
    return w;
}
void add(Wire& a, const Wire& b) { for (int i=0; i<96; ++i) a[i]+=b[i]; }
Wire compute(const std::vector<Trip>& v, size_t begin, size_t end) {
    Table t{};
    for (size_t i=begin; i<end; ++i) t[v[i].hour] += measure(v[i]);
    return pack(t);
}
double maximum(double local) {
    double result=0;
    check(MPI_Reduce(&local,&result,1,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD));
    return result;
}
void barrier() { check(MPI_Barrier(MPI_COMM_WORLD)); }
void reduce(const Wire& in, Wire& out) {
    check(MPI_Reduce(in.data(),out.data(),96,MPI_INT64_T,MPI_SUM,0,MPI_COMM_WORLD));
}
// Rank zero owns distinct receive buffers; the send buffer is immutable until Waitall.
void exchange(const Wire& first, Wire& total, std::vector<Wire>& received,
              bool async, std::vector<MPI_Request>& requests) {
    if (rank_id==0) {
        total=first;
        for (int r=1; r<ranks; ++r) {
            if (async) {
                requests.push_back(MPI_REQUEST_NULL);
                check(MPI_Irecv(received[r].data(),96,MPI_INT64_T,r,10,MPI_COMM_WORLD,&requests.back()));
            } else {
                check(MPI_Recv(received[r].data(),96,MPI_INT64_T,r,10,MPI_COMM_WORLD,MPI_STATUS_IGNORE));
            }
        }
    } else if (async) {
        requests.push_back(MPI_REQUEST_NULL);
        check(MPI_Isend(first.data(),96,MPI_INT64_T,0,10,MPI_COMM_WORLD,&requests.back()));
    } else check(MPI_Send(first.data(),96,MPI_INT64_T,0,10,MPI_COMM_WORLD));
}
void finish(Wire& total, const std::vector<Wire>& received, std::vector<MPI_Request>& requests) {
    if (!requests.empty()) check(MPI_Waitall(static_cast<int>(requests.size()),requests.data(),MPI_STATUSES_IGNORE));
    if (rank_id==0) for (int r=1;r<ranks;++r) add(total,received[r]);
}
void pingpong(int repeats) {
    if (ranks!=2) throw std::runtime_error("pingpong requires exactly two ranks");
    if (!rank_id) std::cout << "bytes,trial,iterations,rtt_s,one_way_MB_s\n";
    std::vector<int> sizes{0,1,8,48,64,256,768,1024,4096,16384,65536,262144,1048576,4194304};
    for (int bytes:sizes) {
        std::vector<char> buffer(std::max(1,bytes),42);
        int iterations=std::max(20,std::min(2000,16777216/std::max(1,bytes)));
        for (int trial=0;trial<=repeats;++trial) {
            barrier(); double start=MPI_Wtime();
            int count=trial ? iterations : 20;
            for (int i=0;i<count;++i) {
                if (!rank_id) {
                    check(MPI_Send(buffer.data(),bytes,MPI_BYTE,1,20,MPI_COMM_WORLD));
                    check(MPI_Recv(buffer.data(),bytes,MPI_BYTE,1,21,MPI_COMM_WORLD,MPI_STATUS_IGNORE));
                } else {
                    check(MPI_Recv(buffer.data(),bytes,MPI_BYTE,0,20,MPI_COMM_WORLD,MPI_STATUS_IGNORE));
                    check(MPI_Send(buffer.data(),bytes,MPI_BYTE,0,21,MPI_COMM_WORLD));
                }
            }
            double rtt=(MPI_Wtime()-start)/count;
            if (!rank_id && trial) std::cout<<bytes<<','<<trial<<','<<count<<','<<rtt<<','<<(2.0*bytes/rtt/1e6)<<'\n';
        }
    }
}
int main(int argc,char** argv) {
    MPI_Init(&argc,&argv);
    MPI_Comm_rank(MPI_COMM_WORLD,&rank_id); MPI_Comm_size(MPI_COMM_WORLD,&ranks);
    MPI_Comm_set_errhandler(MPI_COMM_WORLD,MPI_ERRORS_RETURN);
    try {
        std::cout<<std::fixed<<std::setprecision(9);
        if (argc==3 && std::string(argv[1])=="pingpong") {
            int repeats=std::stoi(argv[2]);
            if (repeats<1) throw std::runtime_error("positive repeats required");
            pingpong(repeats); MPI_Finalize(); return 0;
        }
        if (argc<4 || argc>5) throw std::runtime_error("usage: taxi-mpi FILE collective|blocking|overlap REPEATS [PREFIX_ROWS]; or pingpong REPEATS");
        std::string mode=argv[2]; int repeats=std::stoi(argv[3]);
        if (repeats<1 || (mode!="collective" && mode!="blocking" && mode!="overlap")) throw std::runtime_error("invalid mode or repeats");
        barrier(); double loading=MPI_Wtime();
        std::ifstream file(argv[1],std::ios::binary|std::ios::ate);
        if (!file) throw std::runtime_error("cannot open input");
        auto bytes=file.tellg();
        if (bytes<=0 || bytes%sizeof(Trip)) throw std::runtime_error("invalid input length");
        std::uint64_t rows=static_cast<std::uint64_t>(bytes)/sizeof(Trip);
        if (argc==5) {
            std::string arg=argv[4];
            if (arg.empty() || arg[0]=='-') throw std::runtime_error("invalid prefix rows");
            auto requested=std::stoull(arg);
            if (!requested || requested>rows) throw std::runtime_error("prefix rows outside input");
            rows=requested;
        }
        std::uint64_t root_rows=rows;
        check(MPI_Bcast(&root_rows,1,MPI_UINT64_T,0,MPI_COMM_WORLD));
        if (rows!=root_rows) throw std::runtime_error("ranks see different input sizes");
        const auto base=rows/ranks, extra=rows%ranks;
        const auto count=base+(static_cast<std::uint64_t>(rank_id)<extra);
        const auto begin=base*rank_id+std::min<std::uint64_t>(rank_id,extra);
        std::vector<Trip> trips(count);
        file.seekg(static_cast<std::streamoff>(begin*sizeof(Trip)));
        if (count && !file.read(reinterpret_cast<char*>(trips.data()),static_cast<std::streamsize>(count*sizeof(Trip)))) throw std::runtime_error("short read");
        for (const auto& t:trips) if (t.hour<0 || t.hour>=24 || !std::isfinite(t.lat1) || !std::isfinite(t.lon1) || !std::isfinite(t.lat2) || !std::isfinite(t.lon2) || !std::isfinite(t.miles) || t.miles<0 || t.miles>200 || t.seconds<0) throw std::runtime_error("invalid trip record");
        double load=maximum(MPI_Wtime()-loading);
        char host[MPI_MAX_PROCESSOR_NAME]{}; int host_len;
        check(MPI_Get_processor_name(host,&host_len));
        std::vector<char> hosts(static_cast<size_t>(ranks)*MPI_MAX_PROCESSOR_NAME);
        check(MPI_Gather(host,MPI_MAX_PROCESSOR_NAME,MPI_CHAR,hosts.data(),MPI_MAX_PROCESSOR_NAME,MPI_CHAR,0,MPI_COMM_WORLD));
        if (!rank_id) {
            std::cout<<"load_s,"<<load<<"\nrows,"<<rows<<"\nranks,"<<ranks<<'\n';
            for (int r=0;r<ranks;++r) std::cout<<"host,"<<r<<','<<&hosts[r*MPI_MAX_PROCESSOR_NAME]<<'\n';
        }
        Wire result{};
        for (int trial=0;trial<=repeats;++trial) {
            Wire first{},second{},total{},reduced{};
            std::vector<Wire> received(ranks);
            std::vector<MPI_Request> requests; requests.reserve(ranks);
            barrier(); double start=MPI_Wtime(), split=start, compute_s=0, exchange_s=0, stage_s=0, wait_s=0;
            if (mode=="collective") {
                first=compute(trips,0,trips.size()); compute_s=MPI_Wtime()-start;
                split=MPI_Wtime(); reduce(first,result); exchange_s=MPI_Wtime()-split;
            } else {
                size_t half=trips.size()/2;
                first=compute(trips,0,half); compute_s=MPI_Wtime()-start;
                double stage=MPI_Wtime();
                exchange(first,total,received,mode=="overlap",requests);
                split=MPI_Wtime(); exchange_s=split-stage;
                second=compute(trips,half,trips.size()); compute_s+=MPI_Wtime()-split;
                split=MPI_Wtime(); finish(total,received,requests); wait_s=MPI_Wtime()-split;
                stage_s=MPI_Wtime()-stage;
                reduce(second,reduced);
                result=total; add(result,reduced);
            }
            double elapsed=MPI_Wtime()-start;
            double metrics[6]{elapsed,compute_s,exchange_s,stage_s,wait_s,0}, maxima[6]{};
            check(MPI_Reduce(metrics,maxima,6,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD));
            // Isolated C and W controls for overlap. Excluded from application elapsed time.
            double communication=0,work=0;
            if (mode!="collective") {
                requests.clear(); barrier(); split=MPI_Wtime();
                exchange(first,total,received,false,requests); finish(total,received,requests);
                communication=maximum(MPI_Wtime()-split);
                barrier(); split=MPI_Wtime();
                auto control=compute(trips,trips.size()/2,trips.size());
                work=maximum(MPI_Wtime()-split);
                if (control!=second) throw std::runtime_error("independent computation mismatch");
            }
            if (!rank_id) {
                std::int64_t checksum=0; for (int h=0;h<24;++h) checksum+=result[4*h+2]+result[4*h+3];
                std::cout<<(trial?"trial,":"warmup,")<<trial;
                for (int j=0;j<5;++j) std::cout<<','<<maxima[j];
                std::cout<<','<<communication<<','<<work<<','<<checksum<<'\n';
            }
        }
        if (!rank_id) {
            std::cout<<"hour,trips,metered_m,direct_m,seconds\n";
            for (int h=0;h<24;++h) std::cout<<h<<','<<result[4*h]<<','<<result[4*h+1]<<','<<result[4*h+2]<<','<<result[4*h+3]<<'\n';
        }
        MPI_Finalize(); return 0;
    } catch (const std::exception& e) {
        std::cerr<<"rank "<<rank_id<<": "<<e.what()<<'\n';
        MPI_Abort(MPI_COMM_WORLD,1); return 1;
    }
}
