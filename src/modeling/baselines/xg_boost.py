from xgboost import XGBRegressor

def fit_baseline(x_train, y_train, x_valid, y_valid, settings):
    final_settings = dict(settings)
    early_stopping_rounds = final_settings.pop("early_stopping_round")

    model = XGBRegressor(**final_settings, early_stopping_rounds=early_stopping_rounds)

    # select the number of trees using only the validation portion
    model.fit(x_train, y_train, eval_set=[(x_valid, y_valid)], verbose=False)

    final_settings["n_estimators"] = int(model.best_iteration) + 1

    return model, XGBRegressor(**final_settings), final_settings
