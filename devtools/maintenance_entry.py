import multiprocessing

from src.skill_reroller.maintenance import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
