from ortools.sat.python import cp_model
from data import Employee, ShiftRequirement, DayRequirement
from typing import List, Dict

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SHIFTS = ["Lunch", "Dinner"]
SERVER_ROLES = {"Head", "Lead (Head)", "Lead", "Server"}

IDEAL_DISTRIBUTIONS = {5: (3, 2), 4: (2, 2), 3: (1, 2), 2: (1, 1), 1: (1, 0)}

WEIGHTS = {
    "lead_lunch_fairness": 50,
    "shift_distribution_base": 60,
    "shift_distribution_seniority": 35,
    "seniority_balance": 2,
    "clopening": 30,
    "gender_balance": 5,
}


def generate_schedule(
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
    custom_weights: Dict = None,
):
    """
    Generate optimized employee schedule
    Returns dict with 'schedule', 'penalty_breakdown', and 'diagnostics' keys
    """
    global WEIGHTS

    if custom_weights:
        WEIGHTS = custom_weights
        print(f"Using custom weights: {WEIGHTS}")

    print("Running diagnostics...")
    issues = diagnose_schedule(employees, requirements)

    if issues:
        print("\n=== SCHEDULING ISSUES DETECTED ===")
        for issue in issues:
            print(f"  - {issue}")
        print("=" * 50)
        print("Cannot generate schedule due to the above issues.\n")
        return {"schedule": None, "penalty_breakdown": None, "diagnostics": issues}

    regular_employees = [emp for emp in employees if emp.role != "Trainee"]
    trainees = [emp for emp in employees if emp.role == "Trainee"]

    print(
        f"Scheduling {len(regular_employees)} regular employees ({len(trainees)} trainees will be added manually)"
    )
    print("Diagnostics passed! Building model...")
    model = cp_model.CpModel()

    shifts = _create_shift_variables(model, regular_employees)
    print(f"Created {len(shifts)} shift variables")

    _apply_hard_constraints(model, shifts, regular_employees, requirements)
    penalty_terms = _apply_soft_constraints(
        model, shifts, regular_employees, requirements
    )
    print(f"Objective has {len(penalty_terms)} penalty terms")

    model.Minimize(sum(penalty_terms))

    result = _solve_model(model, shifts, regular_employees)

    if result and result.get("schedule"):
        print("\nApplying post-processing...")
        result["schedule"] = _post_process_schedule(
            result["schedule"], regular_employees, requirements
        )

        for trainee in trainees:
            trainee_schedule = {"name": trainee.name}
            for day in DAYS:
                trainee_schedule[day] = (
                    "Off (Designated)" if trainee.availability[day] == "Off" else "Off"
                )
            result["schedule"].append(trainee_schedule)

        print(
            f"Added {len(trainees)} trainees to schedule (all shifts set to Off for manual assignment)"
        )

    return result


def diagnose_schedule(
    employees: List[Employee], requirements: Dict[str, DayRequirement]
) -> List[str]:
    """
    Check for scheduling impossibilities before running solver
    Returns list of issues (empty if no problems)
    """
    issues = []

    for emp in employees:
        if emp.role == "Trainee":
            continue

        available_days = sum(
            1
            for day in DAYS
            if emp.availability[day] not in ["Off", "Off (Designated)"]
        )

        if emp.max_days > available_days:
            issues.append(
                f"{emp.name}: Wants to work {emp.max_days} days but only has {available_days} "
                f"non-Off days available (needs at least {emp.max_days - available_days} more available days)"
            )

        if emp.max_days == 0 and available_days > 0:
            issues.append(
                f"{emp.name}: Has {available_days} available days but max_days is set to 0 "
                f"(either increase max_days or set all days to 'Off')"
            )

    for day in DAYS:
        day_req = requirements[day]

        for shift_name, shift_req in [
            ("Lunch", day_req.lunch),
            ("Dinner", day_req.dinner),
        ]:
            availability = _count_shift_availability(employees, day, shift_name)

            if availability["servers"] < shift_req.servers:
                issues.append(
                    f"{day} {shift_name}: Need {shift_req.servers} servers but only {availability['servers']} available"
                )

            if availability["runners"] < shift_req.runners:
                issues.append(
                    f"{day} {shift_name}: Need {shift_req.runners} runners but only {availability['runners']} available"
                )

            if availability["hostesses"] < shift_req.hostesses:
                issues.append(
                    f"{day} {shift_name}: Need {shift_req.hostesses} hostesses but only {availability['hostesses']} available"
                )

            if shift_name == "Lunch" and availability["leads"] == 0:
                issues.append(f"{day} Lunch: No Leads available (at least 1 required)")

            if shift_name == "Dinner" and availability["heads"] == 0:
                issues.append(
                    f"{day} Dinner: No Head or Lead(Head) available (at least 1 required)"
                )

    total_days_needed = sum(
        req.lunch.servers
        + req.lunch.runners
        + req.lunch.hostesses
        + req.dinner.servers
        + req.dinner.runners
        + req.dinner.hostesses
        for req in requirements.values()
    )

    total_days_available = sum(
        emp.max_days for emp in employees if emp.role != "Trainee"
    )

    if total_days_available != total_days_needed:
        shortage = abs(total_days_needed - total_days_available)
        comparison = (
            "short by" if total_days_available < total_days_needed else "excess of"
        )
        issues.append(
            f"TOTAL CAPACITY: Need EXACTLY {total_days_needed} employee-days but have "
            f"{total_days_available} ({comparison} {shortage})"
        )

    return issues


def _count_shift_availability(employees, day, shift_name):
    """Count available employees by role for a specific day and shift"""
    availability = {"servers": 0, "runners": 0, "hostesses": 0, "leads": 0, "heads": 0}

    for emp in employees:
        if emp.max_days == 0 or emp.role == "Trainee":
            continue

        avail = emp.availability[day]
        can_work = avail in ["Both", shift_name, f"{shift_name}*"]

        if can_work:
            if emp.role in SERVER_ROLES:
                availability["servers"] += 1
                if emp.role in ["Lead", "Lead (Head)"]:
                    availability["leads"] += 1
                if emp.role in ["Head", "Lead (Head)"]:
                    availability["heads"] += 1
            elif emp.role == "Runner":
                availability["runners"] += 1
            elif emp.role == "Hostess":
                availability["hostesses"] += 1

    return availability


def _create_shift_variables(model: cp_model.CpModel, employees: List[Employee]) -> Dict:
    """Create boolean variables for each employee-day-shift combination"""
    shifts = {}
    for emp_idx, emp in enumerate(employees):
        for day in DAYS:
            for shift in SHIFTS:
                shifts[(emp_idx, day, shift)] = model.NewBoolVar(
                    f"shift_e{emp_idx}_{day}_{shift}"
                )
    return shifts


def _apply_hard_constraints(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
):
    """Apply all hard constraints (must be satisfied)"""
    _add_availability_constraints(model, shifts, employees)
    _add_max_days_constraints(model, shifts, employees)
    _add_shift_requirement_constraints(model, shifts, employees, requirements)
    _add_head_server_constraints(model, shifts, employees)
    _add_lead_server_constraints(model, shifts, employees)


def _add_availability_constraints(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
):
    """Ensure employees only work shifts they're available for"""
    for emp_idx, emp in enumerate(employees):
        for day in DAYS:
            avail = emp.availability[day]

            if avail == "Off":
                model.Add(shifts[(emp_idx, day, "Lunch")] == 0)
                model.Add(shifts[(emp_idx, day, "Dinner")] == 0)
            elif avail == "Lunch":
                model.Add(shifts[(emp_idx, day, "Dinner")] == 0)
            elif avail == "Dinner":
                model.Add(shifts[(emp_idx, day, "Lunch")] == 0)
            elif avail == "Lunch*":
                model.Add(shifts[(emp_idx, day, "Lunch")] == 1)
                model.Add(shifts[(emp_idx, day, "Dinner")] == 0)
            elif avail == "Dinner*":
                model.Add(shifts[(emp_idx, day, "Dinner")] == 1)
                model.Add(shifts[(emp_idx, day, "Lunch")] == 0)
            elif avail == "Both":
                model.Add(
                    shifts[(emp_idx, day, "Lunch")] + shifts[(emp_idx, day, "Dinner")]
                    <= 1
                )


def _add_max_days_constraints(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
):
    """Ensure employees work exactly their requested number of days"""
    for emp_idx, emp in enumerate(employees):
        days_worked = []
        for day in DAYS:
            day_worked = model.NewBoolVar(f"day_worked_e{emp_idx}_{day}")
            model.AddMaxEquality(
                day_worked,
                [shifts[(emp_idx, day, "Lunch")], shifts[(emp_idx, day, "Dinner")]],
            )
            days_worked.append(day_worked)

        model.Add(sum(days_worked) == emp.max_days)


def _add_shift_requirement_constraints(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
):
    """Ensure each shift has exactly the required number of staff"""
    for day in DAYS:
        day_req = requirements[day]

        for shift in SHIFTS:
            req = day_req.lunch if shift == "Lunch" else day_req.dinner

            servers, runners, hostesses = [], [], []

            for emp_idx, emp in enumerate(employees):
                if emp.role in SERVER_ROLES:
                    servers.append(shifts[(emp_idx, day, shift)])
                elif emp.role == "Runner":
                    runners.append(shifts[(emp_idx, day, shift)])
                elif emp.role == "Hostess":
                    hostesses.append(shifts[(emp_idx, day, shift)])

            model.Add(sum(servers) == req.servers)
            model.Add(sum(runners) == req.runners)
            model.Add(sum(hostesses) == req.hostesses)


def _add_head_server_constraints(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
):
    """Ensure head servers only work dinners and at least one head works each dinner"""
    for emp_idx, emp in enumerate(employees):
        if emp.role == "Head":
            for day in DAYS:
                model.Add(shifts[(emp_idx, day, "Lunch")] == 0)

    for day in DAYS:
        heads = [
            shifts[(emp_idx, day, "Dinner")]
            for emp_idx, emp in enumerate(employees)
            if emp.role == "Head"
        ]
        lead_heads = [
            shifts[(emp_idx, day, "Dinner")]
            for emp_idx, emp in enumerate(employees)
            if emp.role == "Lead (Head)"
        ]

        if heads and lead_heads:
            any_head_working = model.NewBoolVar(f"any_head_{day}_dinner")
            model.Add(sum(heads) >= 1).OnlyEnforceIf(any_head_working)
            model.Add(sum(heads) == 0).OnlyEnforceIf(any_head_working.Not())
            model.Add(sum(lead_heads) >= 1).OnlyEnforceIf(any_head_working.Not())
            model.Add(sum(heads + lead_heads) >= 1)
        elif heads:
            model.Add(sum(heads) >= 1)
        elif lead_heads:
            model.Add(sum(lead_heads) >= 1)


def _add_lead_server_constraints(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
):
    """Ensure at least one lead works each lunch shift"""
    for day in DAYS:
        leads = [
            shifts[(emp_idx, day, "Lunch")]
            for emp_idx, emp in enumerate(employees)
            if emp.role in ["Lead", "Lead (Head)"]
        ]

        if leads:
            model.Add(sum(leads) >= 1)


def _apply_soft_constraints(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
) -> List:
    """Apply all soft constraints (minimize penalty for violations)"""
    penalty_terms = []
    num_employees = len(employees)

    penalty_terms.extend(
        _penalty_lead_lunch_fairness(model, shifts, employees, requirements)
    )
    penalty_terms.extend(
        _penalty_shift_distribution(model, shifts, employees, num_employees)
    )
    penalty_terms.extend(
        _penalty_seniority_balance(
            model, shifts, employees, requirements, num_employees
        )
    )
    penalty_terms.extend(_penalty_avoid_clopenings(model, shifts, employees))
    penalty_terms.extend(_penalty_gender_balance(model, shifts, employees))

    return penalty_terms


def _penalty_lead_lunch_fairness(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
) -> List:
    """Penalize uneven distribution of lead servers across lunch shifts"""
    penalty_terms = []

    all_leads = [
        (emp_idx, emp)
        for emp_idx, emp in enumerate(employees)
        if emp.role in ["Lead", "Lead (Head)"] and emp.max_days > 0
    ]

    if not all_leads:
        return penalty_terms

    for emp_idx, emp in all_leads:
        if emp.max_days not in IDEAL_DISTRIBUTIONS:
            continue

        ideal_dinners, ideal_lunches = IDEAL_DISTRIBUTIONS[emp.max_days]
        actual_lunches = sum(shifts[(emp_idx, day, "Lunch")] for day in DAYS)

        lunch_shortage = model.NewIntVar(0, 7, f"lead_lunch_shortage_{emp_idx}")
        model.Add(lunch_shortage == ideal_lunches - actual_lunches)

        for _ in range(WEIGHTS["lead_lunch_fairness"] * 5):
            penalty_terms.append(lunch_shortage)

    lead_counts = {
        day: sum(shifts[(emp_idx, day, "Lunch")] for emp_idx, emp in all_leads)
        for day in DAYS
    }

    min_leads = model.NewIntVar(0, 10, "min_leads_per_day")
    model.AddMinEquality(min_leads, list(lead_counts.values()))

    for day in DAYS:
        model.Add(lead_counts[day] <= min_leads + 1)

    for day in DAYS:
        day_req = requirements[day]
        is_full_open = day_req.lunch.servers == 7

        has_extra = model.NewBoolVar(f"day_has_extra_lead_{day}")
        model.Add(lead_counts[day] == min_leads + 1).OnlyEnforceIf(has_extra)
        model.Add(lead_counts[day] <= min_leads).OnlyEnforceIf(has_extra.Not())

        weight = (
            WEIGHTS["lead_lunch_fairness"] // 10
            if is_full_open
            else WEIGHTS["lead_lunch_fairness"]
        )
        for _ in range(weight):
            penalty_terms.append(has_extra)

    return penalty_terms


def _penalty_shift_distribution(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee], num_employees: int
) -> List:
    """Penalize deviation from ideal dinner/lunch distribution"""
    penalty_terms = []

    for emp_idx, emp in enumerate(employees):
        if emp.max_days == 0 or emp.max_days not in IDEAL_DISTRIBUTIONS:
            continue

        dinners = sum(shifts[(emp_idx, day, "Dinner")] for day in DAYS)
        lunches = sum(shifts[(emp_idx, day, "Lunch")] for day in DAYS)

        ideal_dinners, ideal_lunches = IDEAL_DISTRIBUTIONS[emp.max_days]

        dinner_diff = model.NewIntVar(-7, 7, f"dinner_diff_e{emp_idx}")
        lunch_diff = model.NewIntVar(-7, 7, f"lunch_diff_e{emp_idx}")
        model.Add(dinner_diff == dinners - ideal_dinners)
        model.Add(lunch_diff == lunches - ideal_lunches)

        abs_dinner_diff = model.NewIntVar(0, 7, f"abs_dinner_e{emp_idx}")
        abs_lunch_diff = model.NewIntVar(0, 7, f"abs_lunch_e{emp_idx}")
        model.AddAbsEquality(abs_dinner_diff, dinner_diff)
        model.AddAbsEquality(abs_lunch_diff, lunch_diff)

        total_deviation = abs_dinner_diff + abs_lunch_diff

        for _ in range(WEIGHTS["shift_distribution_base"]):
            penalty_terms.append(total_deviation)

        excess_lunches = model.NewIntVar(0, 7, f"excess_lunch_e{emp_idx}")
        deficit_dinners = model.NewIntVar(0, 7, f"deficit_dinner_e{emp_idx}")
        model.AddMaxEquality(excess_lunches, [lunch_diff, 0])
        model.AddMaxEquality(deficit_dinners, [-dinner_diff, 0])

        seniority_weight = num_employees - emp_idx
        seniority_penalty = WEIGHTS["shift_distribution_seniority"] * (
            seniority_weight**2
        )
        unfavorable_deviation = excess_lunches + deficit_dinners

        for _ in range(seniority_penalty):
            penalty_terms.append(unfavorable_deviation)

    return penalty_terms


def _penalty_seniority_balance(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
    num_employees: int,
) -> List:
    """Penalize seniority imbalance across shifts"""
    penalty_terms = []
    avg_seniority = (num_employees + 1) // 2

    for day in DAYS:
        day_req = requirements[day]

        for shift in SHIFTS:
            req = day_req.lunch if shift == "Lunch" else day_req.dinner

            seniority_contributions = []
            for emp_idx, emp in enumerate(employees):
                emp_seniority = num_employees - emp_idx
                contribution = model.NewIntVar(
                    0, num_employees, f"sen_contrib_e{emp_idx}_{day}_{shift}"
                )
                model.AddMultiplicationEquality(
                    contribution, [emp_seniority, shifts[(emp_idx, day, shift)]]
                )
                seniority_contributions.append(contribution)

            total_seniority = sum(seniority_contributions)
            total_needed = req.servers + req.runners + req.hostesses
            expected_seniority = total_needed * avg_seniority

            deviation = model.NewIntVar(-1000, 1000, f"sen_diff_{day}_{shift}")
            model.Add(deviation == total_seniority - expected_seniority)

            abs_deviation = model.NewIntVar(0, 1000, f"abs_sen_diff_{day}_{shift}")
            model.AddAbsEquality(abs_deviation, deviation)

            for _ in range(WEIGHTS["seniority_balance"]):
                penalty_terms.append(abs_deviation)

    return penalty_terms


def _penalty_avoid_clopenings(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
) -> List:
    """Penalize dinner shifts followed by next-day lunch shifts"""
    penalty_terms = []

    for emp_idx in range(len(employees)):
        for i in range(len(DAYS) - 1):
            clopening = model.NewBoolVar(f"clopen_e{emp_idx}_{i}")
            model.AddMultiplicationEquality(
                clopening,
                [
                    shifts[(emp_idx, DAYS[i], "Dinner")],
                    shifts[(emp_idx, DAYS[i + 1], "Lunch")],
                ],
            )

            for _ in range(WEIGHTS["clopening"]):
                penalty_terms.append(clopening)

    return penalty_terms


def _penalty_gender_balance(
    model: cp_model.CpModel, shifts: Dict, employees: List[Employee]
) -> List:
    """Penalize gender imbalance on server shifts"""
    penalty_terms = []

    for day in DAYS:
        for shift in SHIFTS:
            male_servers = [
                shifts[(emp_idx, day, shift)]
                for emp_idx, emp in enumerate(employees)
                if emp.role in SERVER_ROLES and emp.gender == "M"
            ]

            female_servers = [
                shifts[(emp_idx, day, shift)]
                for emp_idx, emp in enumerate(employees)
                if emp.role in SERVER_ROLES and emp.gender == "F"
            ]

            if male_servers and female_servers:
                imbalance = model.NewIntVar(-20, 20, f"imbal_{day}_{shift}")
                model.Add(imbalance == sum(male_servers) - sum(female_servers))

                abs_imbalance = model.NewIntVar(0, 20, f"abs_imbal_{day}_{shift}")
                model.AddAbsEquality(abs_imbalance, imbalance)

                for _ in range(WEIGHTS["gender_balance"]):
                    penalty_terms.append(abs_imbalance)

    return penalty_terms


def _solve_model(
    model: cp_model.CpModel,
    shifts: Dict,
    employees: List[Employee],
):
    """Solve the constraint satisfaction model"""
    print("Validating model...")
    print(f"Model has {model.Proto().constraints.__len__()} constraints")
    print(f"Model has {model.Proto().variables.__len__()} variables")

    if model.Proto().variables.__len__() == 0:
        print("ERROR: Model has no variables!")
        return None

    print("Solving...")
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 60.0
    solver.parameters.num_workers = 1
    solver.parameters.log_search_progress = False

    try:
        print("Calling solver.Solve()...")
        status = solver.Solve(model)
        print("Solver returned!")
    except Exception as e:
        print(f"SOLVER CRASHED: {e}")
        import traceback

        traceback.print_exc()
        return None

    print(f"\nStatus: {solver.StatusName(status)}")
    print(f"Wall time: {solver.WallTime()}s")

    if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
        print("Extracting schedule...")
        schedule = _extract_schedule(solver, shifts, employees)
        _print_schedule_stats(schedule, employees)
        return {"schedule": schedule}
    else:
        print(f"No feasible solution found. Status: {solver.StatusName(status)}")
        return None


def _extract_schedule(
    solver: cp_model.CpSolver, shifts: Dict, employees: List[Employee]
) -> List[Dict]:
    """Extract schedule from solved model"""
    schedule = []

    for emp_idx, emp in enumerate(employees):
        emp_schedule = {"name": emp.name}

        for day in DAYS:
            lunch = solver.Value(shifts[(emp_idx, day, "Lunch")])
            dinner = solver.Value(shifts[(emp_idx, day, "Dinner")])

            if lunch and dinner:
                emp_schedule[day] = "Both"
            elif lunch:
                emp_schedule[day] = "Lunch"
            elif dinner:
                emp_schedule[day] = "Dinner"
            else:
                emp_schedule[day] = (
                    "Off (Designated)" if emp.availability[day] == "Off" else "Off"
                )

        schedule.append(emp_schedule)

    return schedule


def _post_process_schedule(
    schedule: List[Dict],
    employees: List[Employee],
    requirements: Dict[str, DayRequirement],
) -> List[Dict]:
    """Assign special roles: Dinner (Head), Lunch (Lead), Dinner (Swing)"""
    print("\n=== POST-PROCESSING: Assigning Special Roles ===")

    emp_map = {emp.name: emp for emp in employees}
    swing_tracker = {}

    for day in DAYS:
        day_req = requirements[day]
        is_regular_day = day_req.lunch.servers == 4

        print(f"\n{day} ({'Regular' if is_regular_day else 'Full-Open'}):")

        _assign_dinner_head(schedule, emp_map, day)
        _assign_lunch_lead(schedule, emp_map, day)

        if is_regular_day:
            _assign_dinner_swing(schedule, emp_map, day, swing_tracker)

    print("\n=== Swing Shift Summary ===")
    if swing_tracker:
        for name, day in swing_tracker.items():
            print(f"  {name}: {day}")
    else:
        print("  No swing shifts assigned (no regular days or no regular servers)")

    print("=" * 50)

    return schedule


def _assign_dinner_head(schedule, emp_map, day):
    """Assign Dinner (Head) to highest seniority Head/Lead(Head)"""
    dinner_heads = [
        (emp_idx, emp_map[emp_sched["name"]])
        for emp_idx, emp_sched in enumerate(schedule)
        if emp_sched.get(day) == "Dinner"
        and emp_map.get(emp_sched["name"])
        and emp_map[emp_sched["name"]].role in ["Head", "Lead (Head)"]
    ]

    if dinner_heads:
        dinner_heads.sort(key=lambda x: x[0])
        head_idx, head_emp = dinner_heads[0]
        schedule[head_idx][day] = "Dinner (Head)"
        print(f"  [OK] Dinner (Head): {head_emp.name}")
    else:
        print(f"  [WARN] No Head/Lead(Head) working dinner")


def _assign_lunch_lead(schedule, emp_map, day):
    """Assign Lunch (Lead) to highest seniority Lead/Lead(Head)"""
    lunch_leads = [
        (emp_idx, emp_map[emp_sched["name"]])
        for emp_idx, emp_sched in enumerate(schedule)
        if emp_sched.get(day) == "Lunch"
        and emp_map.get(emp_sched["name"])
        and emp_map[emp_sched["name"]].role in ["Lead", "Lead (Head)"]
    ]

    if lunch_leads:
        lunch_leads.sort(key=lambda x: x[0])
        lead_idx, lead_emp = lunch_leads[0]
        schedule[lead_idx][day] = "Lunch (Lead)"
        print(f"  [OK] Lunch (Lead): {lead_emp.name}")
    else:
        print(f"  [WARN] No Lead/Lead(Head) working lunch")


def _assign_dinner_swing(schedule, emp_map, day, swing_tracker):
    """Assign Dinner (Swing) to highest seniority Server with 'Both' availability"""
    dinner_servers = [
        (emp_idx, emp_map[emp_sched["name"]])
        for emp_idx, emp_sched in enumerate(schedule)
        if emp_sched.get(day) == "Dinner"
        and emp_map.get(emp_sched["name"])
        and emp_map[emp_sched["name"]].role == "Server"
        and emp_map[emp_sched["name"]].availability[day] == "Both"
    ]

    dinner_servers.sort(key=lambda x: x[0])

    for server_idx, server_emp in dinner_servers:
        if server_emp.name not in swing_tracker:
            schedule[server_idx][day] = "Dinner (Swing)"
            swing_tracker[server_emp.name] = day
            print(f"  [OK] Dinner (Swing): {server_emp.name}")
            return

    if dinner_servers:
        print(f"  [WARN] All eligible servers already have swings this week")
    else:
        print(
            f"  [WARN] No eligible servers for swing (need Server role with 'Both' availability)"
        )


def _print_schedule_stats(schedule: List[Dict], employees: List[Employee]):
    """Print schedule statistics for debugging"""
    print("\n=== Schedule Statistics ===")

    clopening_count = 0
    for emp_idx, emp_sched in enumerate(schedule):
        for i in range(len(DAYS) - 1):
            today = emp_sched[DAYS[i]]
            tomorrow = emp_sched[DAYS[i + 1]]

            is_closing = today in ["Dinner", "Dinner (Head)", "Dinner (Swing)", "Both"]
            is_opening = tomorrow in ["Lunch", "Lunch (Lead)", "Both"]

            if is_closing and is_opening:
                clopening_count += 1
                print(
                    f"  WARNING: {employees[emp_idx].name} has clopening: {DAYS[i]} ({today}) -> {DAYS[i+1]} ({tomorrow})"
                )

    print(f"\nTotal clopening: {clopening_count}")
    print("=" * 30)
