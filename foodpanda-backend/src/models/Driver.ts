import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface DriverAttributes {
  id: string;
  userId: string;
  vehicleType: string;
  vehicleNumber: string;
  licenseNumber: string;
  isAvailable: boolean;
  currentLatitude?: number;
  currentLongitude?: number;
  rating?: number;
}

interface DriverCreationAttributes extends Optional<DriverAttributes, 'id' | 'currentLatitude' | 'currentLongitude' | 'rating'> {}

class Driver extends Model<DriverAttributes, DriverCreationAttributes> implements DriverAttributes {
  public id!: string;
  public userId!: string;
  public vehicleType!: string;
  public vehicleNumber!: string;
  public licenseNumber!: string;
  public isAvailable!: boolean;
  public currentLatitude?: number;
  public currentLongitude?: number;
  public rating?: number;
}

Driver.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    userId: {
      type: DataTypes.UUID,
      allowNull: false,
      unique: true,
      field: 'user_id',
      references: {
        model: 'users',
        key: 'id',
      },
    },
    vehicleType: {
      type: DataTypes.STRING(50),
      allowNull: false,
      field: 'vehicle_type',
    },
    vehicleNumber: {
      type: DataTypes.STRING(20),
      allowNull: false,
      field: 'vehicle_number',
    },
    licenseNumber: {
      type: DataTypes.STRING(50),
      allowNull: false,
      field: 'license_number',
    },
    isAvailable: {
      type: DataTypes.BOOLEAN,
      defaultValue: false,
      field: 'is_available',
    },
    currentLatitude: {
      type: DataTypes.DECIMAL(10, 8),
      allowNull: true,
      field: 'current_latitude',
    },
    currentLongitude: {
      type: DataTypes.DECIMAL(11, 8),
      allowNull: true,
      field: 'current_longitude',
    },
    rating: {
      type: DataTypes.DECIMAL(3, 2),
      allowNull: true,
    },
  },
  {
    sequelize,
    modelName: 'Driver',
    tableName: 'drivers',
    timestamps: true,
    underscored: true,
  }
);

export default Driver;
