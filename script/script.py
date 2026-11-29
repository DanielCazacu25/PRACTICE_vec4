import subprocess
import random
import os
import argparse
import shutil

def run_test(test, seed, sim_nr, gen_log, err_log):

    command = fr'call "{args.settings}" && xsim vec4_top_behav -R -testplusarg "UVM_TESTNAME={test}" -sv_seed {seed} -cov_db_name {test}_{seed}'
    result = subprocess.run(
                args = command,
                shell = True,
                cwd = folder,
                capture_output = True,
                text = True
            )
    text = result.stdout.splitlines()
    sim_finished = 0
    problems_list = []
    warnings = 0
    errors = 0
    fatal = 0
    sva = 0
    sb_passed = 0
    for i in text :
        if(i.startswith("UVM_WARNING :")) :
            warnings = int(i.split(":")[1])
        if(i.startswith("UVM_WARNING ") and not i.startswith("UVM_WARNING :")) :
            problems_list.append(i)
        if(i.startswith("UVM_ERROR :")) :
            errors = int(i.split(":")[1])
        if(i.startswith("UVM_ERROR ") and not i.startswith("UVM_ERROR :")) :
            problems_list.append(i)
        if(i.startswith("UVM_FATAL :")) :
            fatal = int(i.split(":")[1])
            sim_finished = 1
        if(i.startswith("UVM_FATAL ") and not i.startswith("UVM_FATAL :")) :
            problems_list.append(i)
        if("[SVA]" in i) :
            sva = sva + 1
            problems_list.append(i)
        if("Test PASSED" in i) :
            sb_passed = 1

    header = f"Test : {test} |Seed : {seed} |Simulation : {sim_nr}"

    if(sim_finished == 0 or result.returncode != 0) :
        gen_log.write(f"{header} : Failed to end the simulation\n")
        err_log.write(f"==={header}===\n")
        err_log.write(f"{result.stderr}\nError code : {result.returncode}\n")
        for i in problems_list :
            err_log.write(f"{i}\n")
        return 2

    ok = 1
    if(warnings != 0 or errors != 0 or fatal != 0 or sva != 0) :
        ok = 0
    if(sb_passed == 0) :
        ok = 0
        problems_list.append("Scoreboard did not report PASS")

    if(ok == 1) :
        gen_log.write(f"{header} : PASS\n")
        return 1

    gen_log.write(f"{header} : FAIL\n")
    err_log.write(f"==={header}===\n")
    for i in problems_list :
        err_log.write(f"{i}\n")
    return 0

def run_with_rerun(test, seed, sim_nr, gen_log, err_log):
    status = run_test(test, seed, sim_nr, gen_log, err_log)
    if(status != 2) :
        return status

    status = run_test(test, seed, sim_nr, gen_log, err_log)
    if(status == 1) :
        gen_log.write(f"Test : {test} |Seed : {seed} |Simulation : {sim_nr} : Rerun PASSED\n")
        return 2
    gen_log.write(f"Test : {test} |Seed : {seed} |Simulation : {sim_nr} : Rerun FAILED\n")
    return 0


parser = argparse.ArgumentParser()
parser.add_argument('--number', type = int, default = 10)
parser.add_argument("--folder", type = str, default = r'C:\Users\danie\Desktop\Module_Verilog\project_4\project_4.sim\sim_1\behav\xsim')
parser.add_argument("--settings", type = str, default = r'D:\Verilog\2025.2.1\Vivado\settings64.bat')
args = parser.parse_args()
if(args.number < 1) :
    parser.error("Invalid number | The number of simulation can't be less that one")
if(os.path.isdir(args.folder) == False) :
    parser.error("Invalid folder path")
if(os.path.basename(args.settings) != "settings64.bat") :
    parser.error("Wrong file selected")
if(os.path.isfile(args.settings) == False) :
    parser.error("Wrong path to settings64 file")

numb_tests = args.number
folder = args.folder
pass_count = 0
fail_count = 0
rerun = 0
folder_script = os.path.dirname(os.path.abspath(__file__))
principal_folder = os.path.dirname(folder_script)
folder_path = os.path.join(principal_folder, "logs")
os.makedirs(folder_path, exist_ok = True)
cov_dir = os.path.join(folder_path, "coverage")
shutil.rmtree(os.path.join(folder, "xsim.covdb"), ignore_errors = True)
shutil.rmtree(cov_dir, ignore_errors = True)
general_logs = os.path.join(folder_path, "summary.txt")
errors_logs = os.path.join(folder_path, "errors.txt")
random_tests = ["vec4_test"]
directed_tests = ["vec4_sat_test", "vec4_neg_test", "vec4_satflag_test", "vec4_rst_test"]
seed = random.sample(range(1, 2**31), numb_tests)

with open(general_logs, "w") as gen_log:
    with open(errors_logs, "w") as err_log:
        for current_sim, current_seed in zip(range(1, numb_tests + 1), seed):
            for current_test in random_tests :
                status = run_with_rerun(current_test, current_seed, current_sim, gen_log, err_log)
                if(status == 1) :
                    pass_count = pass_count + 1
                elif(status == 2) :
                    rerun = rerun + 1
                else :
                    fail_count = fail_count + 1

        for current_test in directed_tests :
            status = run_with_rerun(current_test, 1, 1, gen_log, err_log)
            if(status == 1) :
                pass_count = pass_count + 1
            elif(status == 2) :
                rerun = rerun + 1
            else :
                fail_count = fail_count + 1

if(fail_count == 0) :
    command = fr'call "{args.settings}" && xcrg -report_format html -dir xsim.covdb -report_dir "{cov_dir}"'
    subprocess.run(args = command, shell = True, cwd = folder, capture_output = True, text = True)
else :
    print("Coverage report not generated due to failing tests")

total = numb_tests * len(random_tests) + len(directed_tests)
print(f"Summary: {total} tests were executed | {pass_count} passed | {fail_count} failed | {rerun} passed on rerun (tool crash)")